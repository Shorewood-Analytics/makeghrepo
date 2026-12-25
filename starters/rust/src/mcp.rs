//! MCP over newline-delimited JSON-RPC. Stdout is reserved for protocol responses.

use std::io::{self, BufRead, Write};

use application::{AppResult, NAME, status};
use serde_json::{Value, json};

const VERSIONS: [&str; 4] = ["2025-11-25", "2025-06-18", "2025-03-26", "2024-11-05"];

fn error(id: &Value, code: i32, message: &str) -> Value {
    json!({"jsonrpc": "2.0", "id": id, "error": {"code": code, "message": message}})
}

fn response(line: &str) -> Option<Value> {
    let Ok(request) = serde_json::from_str::<Value>(line) else {
        return Some(error(&Value::Null, -32700, "Parse error"));
    };
    if request["jsonrpc"] != "2.0" {
        return Some(error(&Value::Null, -32600, "Invalid request"));
    }
    let id = request.get("id")?; // Notifications have no reply.
    if request.get("params").is_some_and(|p| !p.is_object()) {
        return Some(error(id, -32602, "Invalid params"));
    }
    let params = &request["params"];
    let result = match request["method"].as_str() {
        Some("initialize") => {
            let version = params["protocolVersion"]
                .as_str()
                .filter(|v| VERSIONS.contains(v))
                .unwrap_or(VERSIONS[0]);
            json!({
                "protocolVersion": version,
                "capabilities": {"tools": {}},
                "serverInfo": {"name": NAME, "version": env!("CARGO_PKG_VERSION")}
            })
        }
        Some("ping") => json!({}),
        Some("tools/list") => json!({"tools": [{
            "name": "app_status",
            "description": "Report the application status",
            "inputSchema": {"type": "object", "properties": {}, "additionalProperties": false}
        }]}),
        Some("tools/call") => {
            if params["name"] != "app_status"
                || params.get("arguments").is_some_and(|v| v != &json!({}))
            {
                return Some(error(id, -32602, "Unknown tool or invalid arguments"));
            }
            json!({"content": [{"type": "text", "text": status().to_string()}]})
        }
        _ => return Some(error(id, -32601, "Method not found")),
    };
    Some(json!({"jsonrpc": "2.0", "id": id, "result": result}))
}

pub fn run() -> AppResult<()> {
    let mut output = io::stdout().lock();
    for line in io::stdin().lock().lines() {
        if let Some(reply) = response(&line?) {
            writeln!(output, "{reply}")?;
            output.flush()?;
        }
    }
    Ok(())
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn ignores_notifications_and_rejects_unknown_tools() {
        assert!(response(r#"{"jsonrpc":"2.0","method":"notifications/initialized"}"#).is_none());
        let reply = response(
            r#"{"jsonrpc":"2.0","id":7,"method":"tools/call","params":{"name":"missing"}}"#,
        )
        .unwrap();
        assert_eq!(reply["id"], 7);
        assert_eq!(reply["error"]["code"], -32602);
    }
}
