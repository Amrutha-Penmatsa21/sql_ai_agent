from flask import Flask, jsonify, request
from flask_cors import CORS
import os
import sqlite3
import pandas as pd

from langchain_community.llms import Ollama
from langchain_core.prompts import PromptTemplate

# ---------- Config ----------
BASE_DIR = os.path.dirname(os.path.abspath(__file__))
DATA_DIR = os.path.join(BASE_DIR, "data")
DB_PATH = os.path.join(DATA_DIR, "uploaded_data.db")
TABLE_NAME = "uploaded_table"

# Ensure data directory exists
os.makedirs(DATA_DIR, exist_ok=True)

app = Flask(__name__)
CORS(app)  # allow React (different port) to call this backend


# ---------- Helper functions ----------
def get_db_connection():
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row  # rows as dict-like
    return conn


def load_dataframe_to_sqlite(df: pd.DataFrame, table_name: str = TABLE_NAME):
    """Replace (drop + recreate) a table with the contents of df."""
    conn = get_db_connection()
    df.to_sql(table_name, conn, if_exists="replace", index=False)
    conn.close()


def get_table_schema(table_name: str = TABLE_NAME) -> str:
    """Return a simple text description of the SQLite table schema."""
    if not os.path.exists(DB_PATH):
        return "No database found."

    conn = get_db_connection()
    cursor = conn.execute(f"PRAGMA table_info({table_name});")
    cols = cursor.fetchall()
    conn.close()

    if not cols:
        return f"Table {table_name} has no columns or does not exist."

    schema_lines = []
    for col in cols:
        # PRAGMA table_info returns: cid, name, type, notnull, dflt_value, pk
        col_name = col["name"]
        col_type = col["type"]
        schema_lines.append(f"{col_name} ({col_type})")

    return "Columns: " + ", ".join(schema_lines)


def run_sql_query(sql: str):
    """Run a SELECT-type SQL query and return rows + column names."""
    # Basic safety: only allow SELECT queries
    stripped = sql.strip().lower()
    if not stripped.startswith("select"):
        raise ValueError("Only SELECT queries are allowed.")

    conn = get_db_connection()
    try:
        cursor = conn.execute(sql)
        rows = cursor.fetchall()
        columns = [col[0] for col in cursor.description] if cursor.description else []
    finally:
        conn.close()

    results = [dict(row) for row in rows]
    return columns, results


# ---------- LLM setup (Ollama via LangChain) ----------
# Ensure you have run in a terminal:  ollama pull llama3.1
llm = Ollama(model="llama3.1")

SQL_PROMPT = PromptTemplate(
    input_variables=["schema", "question", "table_name"],
    template=(
        "You are an expert data analyst.\n"
        "A user will ask questions about a single SQLite table named {table_name}.\n"
        "Here is the table schema:\n"
        "{schema}\n\n"
        "Write a single valid SQLite SELECT query (no explanation, no backticks) "
        "that answers this question:\n"
        "{question}"
    ),
)


def generate_sql_from_question(question: str, table_name: str = TABLE_NAME) -> str:
    """Use the LLM to generate a SQL query from a natural-language question."""
    schema_text = get_table_schema(table_name)
    prompt = SQL_PROMPT.format(schema=schema_text, question=question, table_name=table_name)
    sql = llm.invoke(prompt)

    # Basic cleanup: strip spaces and remove ```
    sql = sql.strip()
    if sql.lower().startswith("```"):
        sql = sql.strip("`")
    return sql


def is_suspicious_result(columns, rows):
    """
    Very basic heuristic to decide if a result looks suspicious.
    - 0 rows is suspicious.
    - For GROUP BY style queries, 1 row may be suspicious if more categories are expected.
    This is deliberately simple and only for demo.
    """
    if len(rows) == 0:
        return True

    # If only one row and there is a column named like 'count' or 'total', accept it.
    lowered_cols = [c.lower() for c in columns]
    if len(rows) == 1:
        if any("count" in c or "total" in c or "sum" in c for c in lowered_cols):
            return False  # one aggregated row is okay

    # Otherwise, consider it acceptable by default
    return False


REVISE_SQL_PROMPT = PromptTemplate(
    input_variables=["schema", "bad_sql", "error_message", "question", "table_name"],
    template=(
        "You previously wrote this SQL query for a SQLite table named {table_name}:\n"
        "{bad_sql}\n\n"
        "It caused a problem or produced suspicious results. Error or issue:\n"
        "{error_message}\n\n"
        "Table schema:\n"
        "{schema}\n\n"
        "Write a better SINGLE SQLite SELECT query (no explanation, no backticks) "
        "that correctly answers this question:\n"
        "{question}"
    ),
)


def revise_sql(bad_sql: str, error_message: str, question: str, table_name: str = TABLE_NAME) -> str:
    schema_text = get_table_schema(table_name)
    prompt = REVISE_SQL_PROMPT.format(
        schema=schema_text,
        bad_sql=bad_sql,
        error_message=error_message,
        question=question,
        table_name=table_name,
    )
    sql = llm.invoke(prompt)
    sql = sql.strip()
    if sql.lower().startswith("```"):
        sql = sql.strip("`")
    return sql


SUMMARY_PROMPT = PromptTemplate(
    input_variables=["question", "columns", "rows_preview"],
    template=(
        "You are a data analyst explaining query results to a non-technical user.\n"
        "The user asked:\n"
        "{question}\n\n"
        "The result has columns:\n"
        "{columns}\n\n"
        "Here is a small preview of the rows:\n"
        "{rows_preview}\n\n"
        "Write 2-3 short bullet points (no numbering) summarizing the most important insights.\n"
        "Be concise."
    ),
)


def summarize_results(question: str, columns, rows, max_rows: int = 10) -> str:
    """Use the LLM to generate a brief natural-language summary of the results."""
    if not columns or not rows:
        return "No data was returned, so there is nothing to summarize."

    preview = rows[:max_rows]
    lines = []
    for r in preview:
        parts = [f"{col}={r.get(col)}" for col in columns]
        lines.append("; ".join(parts))
    rows_preview_text = "\n".join(lines)

    prompt = SUMMARY_PROMPT.format(
        question=question,
        columns=", ".join(columns),
        rows_preview=rows_preview_text,
    )
    text = llm.invoke(prompt)
    return text.strip()


# ---------- Routes ----------
@app.route("/ping", methods=["GET"])
def ping():
    return jsonify({"message": "Backend is alive"}), 200


@app.route("/upload", methods=["POST"])
def upload_file():
    """
    Accept a CSV or Excel file, store it, and load into SQLite as table 'uploaded_table'.
    """
    if "file" not in request.files:
        return jsonify({"error": "No file part in the request"}), 400

    file = request.files["file"]

    if file.filename == "":
        return jsonify({"error": "No selected file"}), 400

    filename = file.filename.lower()

    # Save the uploaded file to disk in data/ for debugging/reuse
    save_path = os.path.join(DATA_DIR, file.filename)
    file.save(save_path)

    # Determine file type and read into pandas DataFrame
    try:
        if filename.endswith(".csv"):
            df = pd.read_csv(save_path)
        elif filename.endswith(".xlsx") or filename.endswith(".xls"):
            df = pd.read_excel(save_path)
        else:
            return jsonify({"error": "Unsupported file type. Use .csv or .xlsx"}), 400
    except Exception as e:
        return jsonify({"error": f"Failed to read file: {str(e)}"}), 400

    # Basic validation: must have at least 1 column
    if df.shape == 0:
        return jsonify({"error": "File has no columns"}), 400

    # Load into SQLite as 'uploaded_table'
    try:
        load_dataframe_to_sqlite(df, table_name=TABLE_NAME)
    except Exception as e:
        return jsonify({"error": f"Failed to load into database: {str(e)}"}), 500

    # Return basic info for UI
    columns = list(df.columns)
    row_count = len(df)

    return jsonify(
        {
            "message": "File uploaded and stored successfully",
            "columns": columns,
            "row_count": row_count,
            "db_path": DB_PATH,
            "table_name": TABLE_NAME,
        }
    ), 200


@app.route("/ask", methods=["POST"])
def ask_about_data():
    """
    Accept a natural language question, generate SQL, execute it, optionally retry once,
    and return results plus explanation and summary.
    Expects JSON: { "question": "..." }
    """
    data = request.get_json(silent=True) or {}
    question = data.get("question", "").strip()

    if not question:
        return jsonify({"error": "Question is required"}), 400

    if not os.path.exists(DB_PATH):
        return jsonify({"error": "No database found. Please upload a file first."}), 400

    # 1. Generate initial SQL using LLM
    try:
        sql_query = generate_sql_from_question(question, table_name=TABLE_NAME)
    except Exception as e:
        return jsonify({"error": f"Failed to generate SQL: {str(e)}"}), 500

    used_retry = False
    columns = []
    rows = []

    # Helper to run query with safety and get potential error text
    def try_run(sql: str):
        try:
            cols, rs = run_sql_query(sql)
            return cols, rs, None
        except ValueError as ve:
            return [], [], str(ve)
        except Exception as e:
            return [], [], str(e)

    # 2. First attempt
    columns, rows, first_error = try_run(sql_query)

    # Decide if we should retry
    should_retry = False
    retry_reason = ""

    if first_error is not None:
        should_retry = True
        retry_reason = first_error
    elif is_suspicious_result(columns, rows):
        should_retry = True
        retry_reason = "Result looked suspicious (e.g., zero rows)."

    # 3. Optional retry with revised SQL
    if should_retry:
        try:
            new_sql = revise_sql(
                bad_sql=sql_query,
                error_message=retry_reason,
                question=question,
                table_name=TABLE_NAME,
            )
            sql_query = new_sql  # replace with revised SQL
            used_retry = True
            columns, rows, second_error = try_run(sql_query)

            if second_error is not None:
                # Retry also failed; return that error
                return jsonify(
                    {
                        "error": f"Retry also failed: {second_error}",
                        "sql_query": sql_query,
                        "used_retry": used_retry,
                    }
                ), 500
        except Exception as e:
            return jsonify(
                {
                    "error": f"Failed during SQL revision: {str(e)}",
                    "sql_query": sql_query,
                    "used_retry": used_retry,
                }
            ), 500

    # 4. Build explanation + summary
    if columns:
        explanation = (
            f"The query returned {len(rows)} row(s) with columns: "
            + ", ".join(columns)
        )
    else:
        explanation = "The query ran, but no columns were returned."

    if used_retry:
        explanation += " The agent adjusted the SQL once to improve the result."

    try:
        summary = summarize_results(question, columns, rows)
    except Exception as e:
        summary = f"Could not generate summary: {str(e)}"

    return jsonify(
        {
            "question": question,
            "sql_query": sql_query,
            "columns": columns,
            "rows": rows,
            "explanation": explanation,
            "used_retry": used_retry,
            "summary": summary,
        }
    ), 200


if __name__ == "__main__":
    # Run on port 5000 by default
    app.run(host="127.0.0.1", port=5000, debug=True)
