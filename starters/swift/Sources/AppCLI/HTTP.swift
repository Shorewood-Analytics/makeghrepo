import Application
import Foundation
import NIOCore
import NIOHTTP1
import NIOPosix

private struct Resource: Sendable {
  let mime: String
  let data: Data
}

// Load only explicitly public files before accepting connections.
private func assets() throws -> [String: Resource] {
  let local = URL(fileURLWithPath: FileManager.default.currentDirectoryPath)
  let bin = Bundle.main.executableURL?.deletingLastPathComponent()
  let installed = bin?.deletingLastPathComponent().appendingPathComponent("share/quiet-otter")
  let root = bin?.lastPathComponent == "bin" ? installed ?? local : local
  var files: [String: Resource] = [:]
  for (file, mime) in [
    ("index.html", "text/html; charset=utf-8"),
    ("style.css", "text/css; charset=utf-8"),
    ("app.js", "text/javascript; charset=utf-8"),
    ("app.wasm", "application/wasm"),
  ] {
    let data = try Data(contentsOf: root.appendingPathComponent("web/\(file)"))
    files["/\(file)"] = Resource(mime: mime, data: data)
    files["/web/\(file)"] = files["/\(file)"]
  }
  files["/"] = files["/index.html"]
  files["/app"] = files["/index.html"]
  files["/openapi.json"] = Resource(
    mime: "application/json",
    data: try Data(contentsOf: root.appendingPathComponent("openapi.json")))
  return files
}

private final class Handler: ChannelInboundHandler {
  typealias InboundIn = HTTPServerRequestPart
  typealias OutboundOut = HTTPServerResponsePart
  private let files: [String: Resource]

  init(files: [String: Resource]) {
    self.files = files
  }

  func channelRead(context: ChannelHandlerContext, data: NIOAny) {
    guard case .head(let request) = unwrapInboundIn(data) else { return }
    let path = String(request.uri.prefix(while: { $0 != "?" }))
    var code = HTTPResponseStatus.ok
    var resource = files[path]
    if request.method != .GET {
      code = .methodNotAllowed
      resource = nil
    } else if path == "/api/status" {
      do {
        resource = Resource(
          mime: "application/json", data: try JSONSerialization.data(withJSONObject: status()))
      } catch {
        code = .internalServerError
      }
    } else if resource == nil {
      code = .notFound
    }
    let body = resource?.data ?? Data(code.reasonPhrase.utf8)
    let head = HTTPResponseHead(
      version: .http1_1, status: code,
      headers: [
        "Content-Type": resource?.mime ?? "text/plain",
        "Content-Length": String(body.count),
        "Connection": "close",
      ])
    context.write(wrapOutboundOut(.head(head)), promise: nil)
    context.write(wrapOutboundOut(.body(.byteBuffer(ByteBuffer(bytes: body)))), promise: nil)
    let channel = context.channel
    context.writeAndFlush(wrapOutboundOut(.end(nil))).whenComplete { _ in
      channel.close(promise: nil)
    }
  }
}

func serve(socket: String) throws {
  let files = try assets()
  let directory = URL(fileURLWithPath: socket).deletingLastPathComponent()
  try FileManager.default.createDirectory(
    at: directory, withIntermediateDirectories: true, attributes: [.posixPermissions: 0o700])
  let bootstrap = ServerBootstrap(group: MultiThreadedEventLoopGroup.singleton)
    .childChannelInitializer { channel in
      channel.pipeline.configureHTTPServerPipeline().flatMapThrowing {
        try channel.pipeline.syncOperations.addHandler(Handler(files: files))
      }
    }
  let mask = umask(0o077)
  defer { umask(mask) }
  let server = try bootstrap.bind(unixDomainSocketPath: socket).wait()
  let signals = [SIGINT, SIGTERM].map { number in
    signal(number, SIG_IGN)
    let source = DispatchSource.makeSignalSource(signal: number, queue: .global())
    source.setEventHandler { server.close(promise: nil) }
    source.resume()
    return source
  }
  defer { signals.forEach { $0.cancel() } }
  try server.closeFuture.wait()
}
