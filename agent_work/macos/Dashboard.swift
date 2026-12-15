import AppKit
import WebKit

@MainActor
final class Dashboard: NSObject, WKNavigationDelegate, WKUIDelegate, NSWindowDelegate {
    let view: WKWebView
    var onFailure: ((String) -> Void)?
    var onProject: ((String) -> Void)?

    private let origin: URL
    private var previews: [NSWindow] = []

    init(origin: URL) {
        self.origin = origin
        view = WKWebView(frame: .zero)
        super.init()
        configure(view)
    }

    private func configure(_ webView: WKWebView) {
        webView.navigationDelegate = self
        webView.uiDelegate = self
        webView.allowsBackForwardNavigationGestures = true
    }

    func load(_ url: URL) {
        guard isLocal(url) else { return }
        view.load(URLRequest(url: url, cachePolicy: .reloadIgnoringLocalCacheData))
    }

    private func isLocal(_ url: URL) -> Bool {
        url.scheme == origin.scheme && url.host == origin.host && url.port == origin.port
            && url.user == nil && url.password == nil
    }

    func webView(_ webView: WKWebView, decidePolicyFor action: WKNavigationAction,
                 decisionHandler: @escaping (WKNavigationActionPolicy) -> Void) {
        guard let url = action.request.url else { return decisionHandler(.cancel) }
        guard isLocal(url) else {
            if action.navigationType == .linkActivated,
               ["https", "http"].contains(url.scheme?.lowercased() ?? ""),
               url.host != nil, url.user == nil, url.password == nil {
                NSWorkspace.shared.open(url)
            }
            return decisionHandler(.cancel)
        }
        if url.path == "/api/export" {
            decisionHandler(.cancel)
            exportJSON(from: webView, url: url)
            return
        }
        decisionHandler(.allow)
    }

    // Fetch with the same project query and web session, rejecting all redirects.
    private func exportJSON(from webView: WKWebView, url: URL) {
        let panel = NSSavePanel()
        panel.nameFieldStringValue = "tack.json"
        guard panel.runModal() == .OK, let destination = panel.url else { return }
        webView.callAsyncJavaScript("""
            const response = await fetch(source, { redirect: 'error' });
            if (!response.ok) throw new Error('HTTP ' + response.status);
            return JSON.stringify(await response.json(), null, 2);
            """, arguments: ["source": url.absoluteString], in: nil, in: .defaultClient) { result in
            do {
                guard let text = try result.get() as? String else { throw CocoaError(.fileReadCorruptFile) }
                try text.write(to: destination, atomically: true, encoding: .utf8)
            } catch {
                NSAlert(error: error).runModal()
            }
        }
    }

    func webView(_ webView: WKWebView, createWebViewWith configuration: WKWebViewConfiguration,
                 for action: WKNavigationAction, windowFeatures: WKWindowFeatures) -> WKWebView? {
        guard action.targetFrame == nil, let url = action.request.url, isLocal(url) else { return nil }
        let preview = WKWebView(frame: .zero, configuration: configuration)
        configure(preview)
        let window = NSWindow(contentRect: NSRect(x: 0, y: 0, width: 920, height: 680),
                              styleMask: [.titled, .closable, .miniaturizable, .resizable],
                              backing: .buffered, defer: false)
        window.isReleasedWhenClosed = false
        window.delegate = self
        window.title = "Tack · 미리보기"
        window.contentView = preview
        previews.append(window)
        window.center()
        window.makeKeyAndOrderFront(nil)
        return preview
    }

    func webViewDidClose(_ webView: WKWebView) {
        if webView !== view { webView.window?.close() }
    }

    func windowWillClose(_ notification: Notification) {
        previews.removeAll { $0 === notification.object as? NSWindow }
    }

    func webView(_ webView: WKWebView, didFinish navigation: WKNavigation!) {
        guard webView === view, let url = view.url, isLocal(url) else { return }
        let query = URLComponents(url: url, resolvingAgainstBaseURL: false)?.queryItems
        if let project = query?.first(where: { $0.name == "project" })?.value, !project.isEmpty {
            onProject?(project)
        }
    }

    private func failed(_ webView: WKWebView, _ error: Error) {
        if (error as NSError).code == NSURLErrorCancelled { return }
        if webView === view {
            onFailure?(error.localizedDescription)
        } else {
            NSAlert(error: error).runModal()
        }
    }

    func webView(_ webView: WKWebView, didFail navigation: WKNavigation!, withError error: Error) {
        failed(webView, error)
    }

    func webView(_ webView: WKWebView, didFailProvisionalNavigation navigation: WKNavigation!,
                 withError error: Error) {
        failed(webView, error)
    }

    func webViewWebContentProcessDidTerminate(_ webView: WKWebView) {
        webView.reload()
    }

    private func alert(_ message: String, cancel: Bool = false) -> NSAlert {
        let dialog = NSAlert()
        dialog.messageText = "Tack"
        dialog.informativeText = message
        dialog.addButton(withTitle: "확인")
        if cancel { dialog.addButton(withTitle: "취소") }
        return dialog
    }

    func webView(_ webView: WKWebView, runJavaScriptAlertPanelWithMessage message: String,
                 initiatedByFrame frame: WKFrameInfo, completionHandler: @escaping () -> Void) {
        alert(message).runModal()
        completionHandler()
    }

    func webView(_ webView: WKWebView, runJavaScriptConfirmPanelWithMessage message: String,
                 initiatedByFrame frame: WKFrameInfo, completionHandler: @escaping (Bool) -> Void) {
        completionHandler(alert(message, cancel: true).runModal() == .alertFirstButtonReturn)
    }

    func webView(_ webView: WKWebView, runJavaScriptTextInputPanelWithPrompt prompt: String,
                 defaultText: String?, initiatedByFrame frame: WKFrameInfo,
                 completionHandler: @escaping (String?) -> Void) {
        let dialog = alert(prompt, cancel: true)
        let field = NSTextField(frame: NSRect(x: 0, y: 0, width: 320, height: 24))
        field.stringValue = defaultText ?? ""
        dialog.accessoryView = field
        dialog.window.initialFirstResponder = field
        completionHandler(dialog.runModal() == .alertFirstButtonReturn ? field.stringValue : nil)
    }

    func webView(_ webView: WKWebView, runOpenPanelWith parameters: WKOpenPanelParameters,
                 initiatedByFrame frame: WKFrameInfo, completionHandler: @escaping ([URL]?) -> Void) {
        let panel = NSOpenPanel()
        panel.allowsMultipleSelection = parameters.allowsMultipleSelection
        panel.canChooseDirectories = parameters.allowsDirectories
        panel.canChooseFiles = !parameters.allowsDirectories
        completionHandler(panel.runModal() == .OK ? panel.urls : nil)
    }
}
