import Cocoa
import WebKit

struct Configuration: Decodable {
    let workspace: String
    let project: String
    let port: Int
}

struct Context: Decodable {
    struct Project: Decodable {
        let id: String
        let name: String
    }
    let project: Project
    let projects: [Project]
}

final class LocalSession: NSObject, URLSessionTaskDelegate {
    func urlSession(_ session: URLSession, task: URLSessionTask,
                    willPerformHTTPRedirection response: HTTPURLResponse, newRequest request: URLRequest,
                    completionHandler: @escaping (URLRequest?) -> Void) {
        completionHandler(nil)
    }
}

@MainActor
final class AppDelegate: NSObject, NSApplicationDelegate {
    private var window: NSWindow!
    private var dashboard: Dashboard!
    private var config: Configuration!
    private var origin: URL!
    private var child: Process?
    private var connecting = false
    private var quitting = false
    private var connected = false
    private let session = URLSession(configuration: .ephemeral, delegate: LocalSession(), delegateQueue: .main)
    private let status = NSTextField(labelWithString: "Tack에 연결하는 중…")

    func applicationDidFinishLaunching(_ notification: Notification) {
        let menu = NSMenu()
        NSApp.mainMenu = menu
        func submenu(_ title: String) -> NSMenu {
            let item = menu.addItem(withTitle: title, action: nil, keyEquivalent: "")
            let sub = NSMenu(title: title)
            item.submenu = sub
            return sub
        }
        let app = submenu("Tack")
        app.addItem(withTitle: "Tack 가리기", action: #selector(NSApplication.hide(_:)), keyEquivalent: "h")
        app.addItem(withTitle: "Tack 종료", action: #selector(NSApplication.terminate(_:)), keyEquivalent: "q")
        let edit = submenu("편집")
        for (name, action, key) in [("실행 취소", "undo:", "z"), ("다시 실행", "redo:", "Z"),
                                    ("오려두기", "cut:", "x"), ("복사", "copy:", "c"),
                                    ("붙여넣기", "paste:", "v"), ("전체 선택", "selectAll:", "a")] {
            edit.addItem(withTitle: name, action: Selector(action), keyEquivalent: key)
        }
        let view = submenu("보기")
        view.addItem(withTitle: "뒤로", action: #selector(back), keyEquivalent: "[").target = self
        view.addItem(withTitle: "앞으로", action: #selector(forward), keyEquivalent: "]").target = self
        view.addItem(withTitle: "새로고침", action: #selector(reload), keyEquivalent: "r").target = self
        let windows = submenu("윈도우")
        windows.addItem(withTitle: "최소화", action: #selector(NSWindow.performMiniaturize(_:)), keyEquivalent: "m")
        windows.addItem(withTitle: "창 닫기", action: #selector(NSWindow.performClose(_:)), keyEquivalent: "w")
        NSApp.windowsMenu = windows

        let frame = NSScreen.main?.visibleFrame ?? NSRect(x: 0, y: 0, width: 1200, height: 800)
        window = NSWindow(contentRect: NSRect(x: 0, y: 0, width: min(1440, frame.width * 0.9),
                                                height: min(950, frame.height * 0.86)),
                          styleMask: [.titled, .closable, .miniaturizable, .resizable],
                          backing: .buffered, defer: false)
        window.title = "Tack"
        window.isReleasedWhenClosed = false
        window.minSize = NSSize(width: 540, height: 420)
        window.center()
        window.setFrameAutosaveName("TackDashboard")
        let loading = NSView()
        status.translatesAutoresizingMaskIntoConstraints = false
        loading.addSubview(status)
        NSLayoutConstraint.activate([status.centerXAnchor.constraint(equalTo: loading.centerXAnchor),
                                     status.centerYAnchor.constraint(equalTo: loading.centerYAnchor)])
        window.contentView = loading
        activate()
        do {
            let file = Bundle.main.resourceURL!.appendingPathComponent("Server.json")
            config = try JSONDecoder().decode(Configuration.self, from: Data(contentsOf: file))
            guard (1...65535).contains(config.port) else { throw CocoaError(.fileReadCorruptFile) }
        } catch {
            fail("앱 설정을 읽을 수 없습니다. tack app install을 다시 실행하세요.", retry: false)
            return
        }
        origin = URL(string: "http://127.0.0.1:\(config.port)/")!
        dashboard = Dashboard(origin: origin)
        dashboard.onProject = { id in UserDefaults.standard.set(id, forKey: "lastProject") }
        dashboard.onFailure = { [weak self] error in self?.fail(error) }
        connect()
    }

    @objc private func back() { dashboard?.view.goBack() }
    @objc private func forward() { dashboard?.view.goForward() }
    @objc private func reload() { connect() }

    private func activate() {
        if window.isMiniaturized { window.deminiaturize(nil) }
        window.makeKeyAndOrderFront(nil)
        NSApp.activate(ignoringOtherApps: true)
    }

    func applicationShouldHandleReopen(_ sender: NSApplication, hasVisibleWindows flag: Bool) -> Bool {
        guard window != nil else { return true }
        activate()
        if !connected && !connecting && dashboard != nil { connect() }
        return true
    }

    func applicationShouldTerminateAfterLastWindowClosed(_ sender: NSApplication) -> Bool { false }

    func applicationWillTerminate(_ notification: Notification) {
        quitting = true
        session.invalidateAndCancel()
        if let process = child, process.isRunning { process.terminate() }
    }

    private func fail(_ reason: String, retry: Bool = true) {
        guard !quitting, window.attachedSheet == nil else { return }
        connecting = false
        connected = false
        let alert = NSAlert()
        alert.messageText = "Tack을 열 수 없습니다"
        alert.informativeText = reason
        if retry { alert.addButton(withTitle: "다시 시도") }
        alert.addButton(withTitle: "종료")
        alert.beginSheetModal(for: window) { [weak self] response in
            if retry && response == .alertFirstButtonReturn { self?.connect() }
            else { NSApp.terminate(nil) }
        }
    }

    private func connect() {
        guard !connecting, !quitting else { return }
        connecting = true
        probe(deadline: Date().addingTimeInterval(15))
    }

    private func probe(deadline: Date) {
        var request = URLRequest(url: origin.appendingPathComponent("api/context"))
        request.timeoutInterval = 3
        request.cachePolicy = .reloadIgnoringLocalCacheData
        session.dataTask(with: request) { [weak self] data, response, error in
            DispatchQueue.main.async {
                guard let self = self, !self.quitting else { return }
                if let http = response as? HTTPURLResponse {
                    guard http.statusCode == 200, let data = data,
                          let context = try? JSONDecoder().decode(Context.self, from: data),
                          !context.project.id.isEmpty else {
                        self.fail("포트 \(self.config.port)에서 Tack 대시보드를 확인할 수 없습니다.")
                        return
                    }
                    self.showDashboard(context)
                    return
                }
                if self.child == nil {
                    guard (error as? URLError)?.code == .cannotConnectToHost else {
                        self.fail(error?.localizedDescription ?? "로컬 서버에 연결할 수 없습니다.")
                        return
                    }
                    do { try self.startServer() }
                    catch { self.fail(error.localizedDescription); return }
                } else if self.child?.isRunning == false {
                    self.child = nil
                    self.fail("서버 시작 실패. 설치한 프로젝트 경로와 tack dashboard 실행 상태를 확인하세요.")
                    return
                }
                guard Date() < deadline else { self.fail("서버 시작 시간이 초과됐습니다."); return }
                DispatchQueue.main.asyncAfter(deadline: .now() + 0.2) { self.probe(deadline: deadline) }
            }
        }.resume()
    }

    private func showDashboard(_ context: Context) {
        connecting = false
        connected = true
        let last = UserDefaults.standard.string(forKey: "lastProject")
        let ids = context.projects.map(\.id)
        let id = [last, config.project, context.project.id].compactMap { $0 }.first { ids.contains($0) }
            ?? context.project.id
        var target = URLComponents(url: origin, resolvingAgainstBaseURL: false)!
        target.queryItems = [URLQueryItem(name: "project", value: id)]
        if window.contentView !== dashboard.view { window.contentView = dashboard.view }
        window.makeFirstResponder(dashboard.view)
        if dashboard.view.url != nil { dashboard.view.reload() }
        else { dashboard.load(target.url!) }
    }

    private func startServer() throws {
        let home = FileManager.default.homeDirectoryForCurrentUser
        let process = Process()
        process.executableURL = home.appendingPathComponent(".local/bin/tack")
        process.arguments = ["--workspace", config.workspace, "dashboard", "--port", String(config.port)]
        process.currentDirectoryURL = URL(fileURLWithPath: config.workspace, isDirectory: true)
        var environment = ProcessInfo.processInfo.environment
        environment["PATH"] = [home.path + "/.local/bin", "/opt/homebrew/bin", "/usr/local/bin",
                               environment["PATH"] ?? "/usr/bin:/bin"].joined(separator: ":")
        process.environment = environment
        process.standardInput = FileHandle.nullDevice
        process.standardOutput = FileHandle.nullDevice
        process.standardError = FileHandle.nullDevice
        process.terminationHandler = { [weak self] proc in
            DispatchQueue.main.async {
                guard let self = self, self.child === proc else { return }
                if self.connecting { return }
                self.child = nil
                if !self.quitting {
                    self.connected = false
                    if self.window.isVisible { self.fail("Tack 서버가 종료됐습니다.") }
                }
            }
        }
        try process.run()
        child = process
    }
}

MainActor.assumeIsolated {
    let app = NSApplication.shared
    let delegate = AppDelegate()
    app.setActivationPolicy(.regular)
    app.delegate = delegate
    withExtendedLifetime(delegate) { app.run() }
}
