use super::{Input, RESOURCE, Value, bounded_line, io, json, run};
use std::io::Write;

fn reply(request: Value) -> Option<Value> {
    let id = request.get("id")?;
    let error = |code, message: &str| json!({"jsonrpc":"2.0", "id":id, "error":{"code":code, "message":message}});
    if request["jsonrpc"] != "2.0" {
        return Some(error(-32600, "Invalid request"));
    }
    let result = match request["method"].as_str() {
        Some("initialize") => json!({
            "protocolVersion": "2025-06-18",
            "capabilities":{"tools":{}},
            "serverInfo":{"name":env!("CARGO_BIN_NAME"), "version":env!("CARGO_PKG_VERSION")}
        }),
        Some("ping") => json!({}),
        Some("tools/list") => {
            let descriptor: Value =
                serde_json::from_str(RESOURCE).expect("checked resource descriptor");
            let cap = &descriptor["capabilities"][0];
            json!({"tools":[{"name":cap["name"],"description":cap["description"],
                "inputSchema":cap["inputSchema"],"outputSchema":cap["outputSchema"]}]})
        }
        Some("tools/call") if request["params"]["name"] == "measure" => {
            let Ok(args) = serde_json::from_value::<Input>(request["params"]["arguments"].clone())
            else {
                return Some(error(-32602, "Expected text"));
            };
            match run(&args) {
                Ok(out) => {
                    json!({"content":[{"type":"text","text":json!(out).to_string()}],"structuredContent":out})
                }
                Err(message) => json!({"isError":true,"content":[{"type":"text","text":message}]}),
            }
        }
        Some("tools/call") => return Some(error(-32602, "Unknown tool")),
        _ => return Some(error(-32601, "Method not found")),
    };
    Some(json!({"jsonrpc":"2.0","id":id,"result":result}))
}

pub fn serve() -> Result<(), &'static str> {
    let mut reader = io::stdin().lock();
    let mut writer = io::stdout().lock();
    while let Some(line) = bounded_line(&mut reader)? {
        let response = match serde_json::from_str(&line) {
            Ok(value) => reply(value),
            Err(_) => Some(
                json!({"jsonrpc":"2.0","id":null,"error":{"code":-32700,"message":"Parse error"}}),
            ),
        };
        if let Some(value) = response {
            writeln!(writer, "{value}")
                .and_then(|_| writer.flush())
                .map_err(|_| "output failed")?;
        }
    }
    Ok(())
}
