import { useState } from "react";
import axios from "axios";
import {
  BarChart,
  Bar,
  XAxis,
  YAxis,
  Tooltip,
  ResponsiveContainer,
} from "recharts";
import "./App.css";

function App() {
  // For ping check
  const [backendMessage, setBackendMessage] = useState("");
  const [pingError, setPingError] = useState("");

  // For file upload
  const [selectedFile, setSelectedFile] = useState(null);
  const [uploadStatus, setUploadStatus] = useState("");
  const [uploadError, setUploadError] = useState("");
  const [uploadedInfo, setUploadedInfo] = useState(null);

  // For ask/SQL
  const [question, setQuestion] = useState("");
  const [askLoading, setAskLoading] = useState(false);
  const [askError, setAskError] = useState("");
  const [sqlQuery, setSqlQuery] = useState("");
  const [resultColumns, setResultColumns] = useState([]);
  const [resultRows, setResultRows] = useState([]);
  const [explanation, setExplanation] = useState("");

  // For chart selection
  const [chartXKey, setChartXKey] = useState("");
  const [chartYKey, setChartYKey] = useState("");

  // For agent retry info
  const [usedRetry, setUsedRetry] = useState(false);

  // For natural-language summary
  const [summary, setSummary] = useState("");

  const handlePing = async () => {
    setBackendMessage("");
    setPingError("");

    try {
      const response = await axios.get("http://127.0.0.1:5000/ping");
      setBackendMessage(response.data.message);
    } catch (err) {
      console.error(err);
      setPingError("Could not reach backend. Is Flask running on port 5000?");
    }
  };

  // IMPORTANT: pick the first file, not the whole FileList
  const handleFileChange = (event) => {
    const file = event.target.files && event.target.files[0];
    setSelectedFile(file || null);
    setUploadStatus("");
    setUploadError("");
    setUploadedInfo(null);
  };

  const handleUpload = async () => {
    if (!selectedFile) {
      setUploadError("Please select a CSV or Excel file first.");
      return;
    }

    setUploadStatus("Uploading...");
    setUploadError("");
    setUploadedInfo(null);

    try {
      const formData = new FormData();
      formData.append("file", selectedFile); // field name must be "file"

      const response = await axios.post(
        "http://127.0.0.1:5000/upload",
        formData,
        {
          headers: {
            "Content-Type": "multipart/form-data",
          },
        }
      );

      setUploadStatus(response.data.message || "Upload successful.");
      setUploadedInfo({
        columns: response.data.columns || [],
        row_count: response.data.row_count || 0,
        table_name: response.data.table_name,
      });

      // Clear any previous results
      setSqlQuery("");
      setResultColumns([]);
      setResultRows([]);
      setAskError("");
      setExplanation("");
      setChartXKey("");
      setChartYKey("");
      setUsedRetry(false);
      setSummary("");
    } catch (err) {
      console.error(err);
      const msg =
        err.response?.data?.error ||
        "Upload failed. Check file type and backend logs.";
      setUploadError(msg);
      setUploadStatus("");
    }
  };

  // Try to auto-pick columns for chart: first non-numeric as X, first numeric as Y
  const pickChartColumns = (columns, rows) => {
    if (!columns || !rows || rows.length === 0) return { xKey: "", yKey: "" };

    // IMPORTANT: use the first row object, not the whole array
    const sample = rows[0];

    let xKey = "";
    let yKey = "";

    for (const col of columns) {
      const value = sample[col];
      if (!xKey && typeof value === "string") {
        xKey = col;
      }
      if (
        !yKey &&
        (typeof value === "number" ||
          (typeof value === "string" && !isNaN(parseFloat(value))))
      ) {
        yKey = col;
      }
    }

    // If we did not find a string xKey, just pick the first column as x
    if (!xKey && columns.length > 0) {
      xKey = columns[0];
    }

    // If we did not find a numeric yKey, no chart
    if (!yKey) {
      return { xKey: "", yKey: "" };
    }

    return { xKey, yKey };
  };

  const handleAsk = async () => {
    if (!question.trim()) {
      setAskError("Please type a question about your data.");
      return;
    }

    setAskLoading(true);
    setAskError("");
    setSqlQuery("");
    setResultColumns([]);
    setResultRows([]);
    setExplanation("");
    setChartXKey("");
    setChartYKey("");
    setUsedRetry(false);
    setSummary("");

    try {
      const response = await axios.post("http://127.0.0.1:5000/ask", {
        question: question.trim(),
      });

      const cols = response.data.columns || [];
      const rows = response.data.rows || [];

      setSqlQuery(response.data.sql_query || "");
      setResultColumns(cols);
      setResultRows(rows);
      setExplanation(response.data.explanation || "");
      setUsedRetry(!!response.data.used_retry);
      setSummary(response.data.summary || "");

      const picked = pickChartColumns(cols, rows);
      setChartXKey(picked.xKey);
      setChartYKey(picked.yKey);
    } catch (err) {
      console.error(err);
      const msg =
        err.response?.data?.error ||
        "Failed to query data. Make sure a file is uploaded.";
      setAskError(msg);
    } finally {
      setAskLoading(false);
    }
  };

  return (
    <div className="app">
      <h1>SQL AI Agent </h1>
      <p>
        Upload CSV/Excel, ask questions in plain English, and see safe SQL,
        tables, charts, and a natural-language result summary.
      </p>

      {/* Ping section */}
      <section className="card">
        <h2>1. Backend Connection Test</h2>
        <button onClick={handlePing}>Ping Backend</button>
        {backendMessage && (
          <p style={{ color: "green", marginTop: "0.5rem" }}>
            Backend says: {backendMessage}
          </p>
        )}
        {pingError && (
          <p style={{ color: "red", marginTop: "0.5rem" }}>{pingError}</p>
        )}
      </section>

      {/* Upload section */}
      <section className="card">
        <h2>2. Upload Data File</h2>
        <p>Supported: .csv, .xlsx</p>

        <input type="file" accept=".csv, .xlsx" onChange={handleFileChange} />

        <button onClick={handleUpload} style={{ marginTop: "0.5rem" }}>
          Upload &amp; Save to Database
        </button>

        {uploadStatus && (
          <p style={{ color: "green", marginTop: "0.5rem" }}>{uploadStatus}</p>
        )}

        {uploadError && (
          <p style={{ color: "red", marginTop: "0.5rem" }}>{uploadError}</p>
        )}

        {uploadedInfo && (
          <div style={{ marginTop: "0.5rem" }}>
            <p>
              <strong>Rows stored:</strong> {uploadedInfo.row_count}
            </p>
            <p>
              <strong>Columns:</strong>{" "}
              {uploadedInfo.columns && uploadedInfo.columns.join(", ")}
            </p>
            <p>
              <strong>Table name:</strong> {uploadedInfo.table_name}
            </p>
          </div>
        )}
      </section>

      {/* Ask/SQL + chart section */}
      <section className="card">
        <h2>3. Ask About Your Data</h2>
        <p>
          Example: "Show total of Amount column" or "Average score by subject".
        </p>

        <textarea
          rows={3}
          style={{ width: "100%", marginTop: "0.5rem" }}
          placeholder="Type your question here..."
          value={question}
          onChange={(e) => setQuestion(e.target.value)}
        />

        <button
          onClick={handleAsk}
          disabled={askLoading}
          style={{ marginTop: "0.5rem" }}
        >
          {askLoading ? "Thinking..." : "Ask Agent"}
        </button>

        {askError && (
          <p style={{ color: "red", marginTop: "0.5rem" }}>{askError}</p>
        )}

        {sqlQuery && (
          <div style={{ marginTop: "0.5rem" }}>
            <p>
              <strong>Generated SQL:</strong>
            </p>
            <pre
              style={{
                background: "#f1f5f9",
                padding: "8px",
                borderRadius: "4px",
                fontSize: "12px",
                overflowX: "auto",
              }}
            >
              {sqlQuery}
            </pre>

            {explanation && (
              <p style={{ marginTop: "0.5rem", fontSize: "13px" }}>
                <strong>Explanation:</strong> {explanation}
              </p>
            )}

            {usedRetry && (
              <p
                style={{
                  marginTop: "0.25rem",
                  fontSize: "12px",
                  color: "#0f766e",
                }}
              >
                The agent revised the SQL once to improve the answer.
              </p>
            )}

            {summary && (
              <div
                style={{
                  marginTop: "0.75rem",
                  fontSize: "13px",
                  background: "#fefce8",
                  borderRadius: "4px",
                  padding: "8px",
                  border: "1px solid #facc15",
                }}
              >
                <strong>Result summary:</strong>
                <div style={{ marginTop: "4px", whiteSpace: "pre-line" }}>
                  {summary}
                </div>
              </div>
            )}
          </div>
        )}

        {resultColumns.length > 0 && (
          <div style={{ marginTop: "0.5rem" }}>
            <p>
              <strong>Results (table):</strong>
            </p>
            <div className="table-wrapper">
              <table>
                <thead>
                  <tr>
                    {resultColumns.map((col) => (
                      <th key={col}>{col}</th>
                    ))}
                  </tr>
                </thead>
                <tbody>
                  {resultRows.map((row, idx) => (
                    <tr key={idx}>
                      {resultColumns.map((col) => (
                        <td key={col}>{row[col]}</td>
                      ))}
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          </div>
        )}

        {chartXKey && chartYKey && resultRows.length > 0 && (
          <div style={{ marginTop: "1rem" }}>
            <p>
              <strong>Results (bar chart):</strong> {chartXKey} vs {chartYKey}
            </p>
            <div style={{ width: "100%", height: 240 }}>
              <ResponsiveContainer>
                <BarChart data={resultRows}>
                  <XAxis dataKey={chartXKey} />
                  <YAxis />
                  <Tooltip />
                  <Bar dataKey={chartYKey} fill="#2563eb" />
                </BarChart>
              </ResponsiveContainer>
            </div>
          </div>
        )}
      </section>
    </div>
  );
}

export default App;
