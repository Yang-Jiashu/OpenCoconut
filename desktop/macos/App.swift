import AppKit
import UniformTypeIdentifiers
import WebKit

@main @MainActor
final class App: NSObject, NSApplicationDelegate, NSWindowDelegate, WKNavigationDelegate, WKUIDelegate, WKDownloadDelegate {
    private let service = LocalService()
    private var window: NSWindow!
    private var web: WKWebView!
    private let message = NSTextField(labelWithString: "正在启动 OpenCoconut…")
    private var origin: URL?
    private var diagnostic = ""
    private var ready = false
    private var quitting: UUID?
    private var downloads: [ObjectIdentifier: (temporary: URL, destination: URL, replace: Bool)] = [:]

    static func main() {
        let application = NSApplication.shared
        let delegate = App()
        application.setActivationPolicy(.regular)
        application.delegate = delegate
        withExtendedLifetime(delegate) { application.run() }
    }

    func applicationDidFinishLaunching(_ notification: Notification) {
        makeMenu()
        let screen = NSScreen.main?.visibleFrame.size ?? NSSize(width: 1280, height: 800)
        window = NSWindow(contentRect: NSRect(x: 0, y: 0, width: min(1440, screen.width * 0.94),
                                              height: min(930, screen.height * 0.9)),
                          styleMask: [.titled, .closable, .resizable, .miniaturizable],
                          backing: .buffered, defer: false)
        window.title = "OpenCoconut"
        window.minSize = NSSize(width: 640, height: 440)
        window.delegate = self
        window.tabbingMode = .disallowed
        window.center()
        let config = WKWebViewConfiguration()
        config.websiteDataStore = .nonPersistent()
        // The remote voice track arrives after the initiating click has expired.
        config.mediaTypesRequiringUserActionForPlayback = .video
        web = WKWebView(frame: .zero, configuration: config)
        web.navigationDelegate = self
        web.uiDelegate = self
        window.contentView = web
        message.translatesAutoresizingMaskIntoConstraints = false
        web.addSubview(message)
        NSLayoutConstraint.activate([message.centerXAnchor.constraint(equalTo: web.centerXAnchor),
                                     message.centerYAnchor.constraint(equalTo: web.centerYAnchor)])
        window.makeKeyAndOrderFront(nil)
        NSApp.activate(ignoringOtherApps: true)

        guard let project = LocalService.project(near: Bundle.main.bundleURL) else {
            return failed("请将应用放在含有 run.py 的 OpenCoconut 文件夹中，或与该文件夹并排放置。")
        }
        do {
            try service.start(in: project, onLine: { [weak self] line in
                guard let self, self.origin == nil else { return }
                if let url = LocalService.endpoint(line) {
                    self.origin = url
                    self.web.load(URLRequest(url: url))
                } else if line.hasPrefix("Downloading ") {
                    self.message.stringValue = "首次运行，正在下载编辑和编译组件…"
                } else if !line.isEmpty {
                    self.diagnostic = String(line.suffix(600))
                }
            }, onExit: { [weak self] in
                guard let self else { return }
                self.origin = nil
                self.web.setMicrophoneCaptureState(.none, completionHandler: nil)
                if self.ready {
                    self.notice("本地服务已停止", "请先复制还未保存的文字，再重新打开 OpenCoconut。")
                } else {
                    self.failed("请确认已安装 Python 3.9 或更新版本，首次启动需要联网。\n" + self.diagnostic)
                }
            })
        } catch { failed("无法启动 Python 3。\n" + error.localizedDescription) }
    }

    private func makeMenu() {
        let bar = NSMenu()
        func menu(_ title: String) -> NSMenu {
            let item = NSMenuItem()
            bar.addItem(item)
            let result = NSMenu(title: title)
            item.submenu = result
            return result
        }
        let app = menu("OpenCoconut")
        app.addItem(withTitle: "隐藏 OpenCoconut", action: #selector(NSApplication.hide(_:)), keyEquivalent: "h")
        app.addItem(withTitle: "退出 OpenCoconut", action: #selector(NSApplication.terminate(_:)), keyEquivalent: "q")
        let file = menu("文件")
        file.addItem(withTitle: "保存并编译", action: #selector(compile), keyEquivalent: "s").target = self
        file.addItem(withTitle: "关闭窗口", action: #selector(NSWindow.performClose(_:)), keyEquivalent: "w")
        // Keep standard editing commands on WebKit's first responder chain.
        let edit = menu("编辑")
        edit.addItem(withTitle: "撤销", action: Selector(("undo:")), keyEquivalent: "z")
        edit.addItem(withTitle: "重做", action: Selector(("redo:")), keyEquivalent: "Z")
        edit.addItem(.separator())
        edit.addItem(withTitle: "剪切", action: #selector(NSText.cut(_:)), keyEquivalent: "x")
        edit.addItem(withTitle: "拷贝", action: #selector(NSText.copy(_:)), keyEquivalent: "c")
        edit.addItem(withTitle: "粘贴", action: #selector(NSText.paste(_:)), keyEquivalent: "v")
        edit.addItem(withTitle: "全选", action: #selector(NSText.selectAll(_:)), keyEquivalent: "a")
        let view = menu("窗口")
        view.addItem(withTitle: "最小化", action: #selector(NSWindow.performMiniaturize(_:)), keyEquivalent: "m")
        NSApp.mainMenu = bar
    }

    @objc private func compile() {
        web.evaluateJavaScript("if (!document.querySelector('dialog[open]')) document.getElementById('compile')?.click()")
    }

    private func notice(_ title: String, _ detail: String) {
        let alert = NSAlert()
        alert.messageText = title
        alert.informativeText = detail
        alert.runModal()
    }

    private func failed(_ detail: String) {
        service.stop()
        notice("OpenCoconut 启动失败", detail)
        NSApp.terminate(nil)
    }

    func windowShouldClose(_ sender: NSWindow) -> Bool {
        NSApp.terminate(nil)
        return false
    }

    func applicationShouldTerminate(_ sender: NSApplication) -> NSApplication.TerminateReply {
        guard ready else { return .terminateNow }
        if quitting != nil { return .terminateLater }
        let id = UUID()
        quitting = id
        func finish(_ saved: Bool) {
            guard self.quitting == id else { return }
            self.quitting = nil
            if saved { return sender.reply(toApplicationShouldTerminate: true) }
            let alert = NSAlert()
            alert.messageText = "未能确认最近的编辑已保存"
            alert.informativeText = "返回编辑可保留窗口中的内容，直接退出可能丢失修改。"
            alert.addButton(withTitle: "返回编辑")
            alert.addButton(withTitle: "直接退出")
            sender.reply(toApplicationShouldTerminate: alert.runModal() == .alertSecondButtonReturn)
        }
        // An immediate close can precede the editor's debounced save.
        web.callAsyncJavaScript("if (typeof save === 'function') await save(); return true",
                                arguments: [:], in: nil, in: .page) { result in
            finish((try? result.get() as? Bool) == true)
        }
        DispatchQueue.main.asyncAfter(deadline: .now() + 8) { finish(false) }
        return .terminateLater
    }

    func applicationWillTerminate(_ notification: Notification) {
        service.stop()
        for pair in downloads.values { try? FileManager.default.removeItem(at: pair.temporary) }
    }

    func webView(_ webView: WKWebView, didFinish navigation: WKNavigation!) {
        ready = true
        message.removeFromSuperview()
        window.makeFirstResponder(webView)
    }

    func webView(_ webView: WKWebView, didFailProvisionalNavigation navigation: WKNavigation!, withError error: Error) {
        if !ready && (error as NSError).code != NSURLErrorCancelled {
            failed("本地编辑器未能加载，请退出后重试。")
        }
    }

    private func external(_ action: WKNavigationAction) {
        guard action.navigationType == .linkActivated, action.sourceFrame.isMainFrame,
              let url = action.request.url, let host = url.host, let scheme = url.scheme,
              ["http", "https"].contains(scheme), url.user == nil, url.password == nil,
              host != "localhost", !host.hasPrefix("127."), host != "[::1]" else { return }
        NSWorkspace.shared.open(url)
    }

    func webView(_ webView: WKWebView, decidePolicyFor action: WKNavigationAction,
                 decisionHandler: @escaping (WKNavigationActionPolicy) -> Void) {
        guard let url = action.request.url, let origin else { return decisionHandler(.cancel) }
        if url.absoluteString.hasPrefix("blob:" + origin.absoluteString + "/") {
            decisionHandler(.download)
        } else if url.scheme == origin.scheme && url.host == origin.host && url.port == origin.port &&
                    url.user == nil && url.password == nil && ["", "/"].contains(url.path) {
            decisionHandler(.allow)
        } else {
            decisionHandler(.cancel)
            external(action)
        }
    }

    func webView(_ webView: WKWebView, createWebViewWith configuration: WKWebViewConfiguration,
                 for action: WKNavigationAction, windowFeatures: WKWindowFeatures) -> WKWebView? {
        external(action)
        return nil
    }

    func webView(_ webView: WKWebView, requestMediaCapturePermissionFor requester: WKSecurityOrigin,
                 initiatedByFrame frame: WKFrameInfo, type: WKMediaCaptureType,
                 decisionHandler: @escaping @MainActor @Sendable (WKPermissionDecision) -> Void) {
        guard ready, webView === web, frame.isMainFrame, type == .microphone, let origin,
              requester.protocol == origin.scheme, requester.host == origin.host,
              requester.port == origin.port, webView.url?.scheme == origin.scheme,
              webView.url?.host == origin.host, webView.url?.port == origin.port
            else { return decisionHandler(.deny) }
        // Leave the microphone decision to WebKit and the system privacy prompt.
        decisionHandler(.prompt)
    }

    func webView(_ webView: WKWebView, runOpenPanelWith parameters: WKOpenPanelParameters,
                 initiatedByFrame frame: WKFrameInfo, completionHandler: @escaping ([URL]?) -> Void) {
        let panel = NSOpenPanel()
        panel.canChooseDirectories = parameters.allowsDirectories
        panel.canChooseFiles = !parameters.allowsDirectories
        panel.allowsMultipleSelection = parameters.allowsMultipleSelection
        panel.beginSheetModal(for: window) { answer in
            completionHandler(answer == .OK ? panel.urls : nil)
        }
    }

    func webView(_ webView: WKWebView, navigationAction: WKNavigationAction, didBecome download: WKDownload) {
        download.delegate = self
    }

    func download(_ download: WKDownload, decideDestinationUsing response: URLResponse,
                  suggestedFilename: String, completionHandler: @escaping (URL?) -> Void) {
        let name = (suggestedFilename as NSString).lastPathComponent
        let type: UTType
        switch response.mimeType {
        case "image/png": type = .png
        case "application/pdf": type = .pdf
        case "application/zip": type = .zip
        default:
            // WebKit can omit the type on a same-origin blob download.
            switch (name as NSString).pathExtension.lowercased() {
            case "pdf": type = .pdf
            case "zip": type = .zip
            case "png": type = .png
            default: return completionHandler(nil)
            }
        }
        guard let suffix = type.preferredFilenameExtension else { return completionHandler(nil) }
        let panel = NSSavePanel()
        panel.allowedContentTypes = [type]
        panel.nameFieldStringValue = name.lowercased().hasSuffix("." + suffix)
            ? name : "OpenCoconut." + suffix
        panel.beginSheetModal(for: window) { answer in
            guard answer == .OK, let url = panel.url else { return completionHandler(nil) }
            // WKDownload requires a new file. Replace an existing export only
            // after every byte has arrived and the user confirmed overwrite.
            let temp = url.deletingLastPathComponent().appendingPathComponent(".OpenCoconut-" + UUID().uuidString)
            self.downloads[ObjectIdentifier(download)] = (temp, url, FileManager.default.fileExists(atPath: url.path))
            completionHandler(temp)
        }
    }

    func downloadDidFinish(_ download: WKDownload) {
        guard let pair = downloads.removeValue(forKey: ObjectIdentifier(download)) else { return }
        let files = FileManager.default
        do {
            if pair.replace && files.fileExists(atPath: pair.destination.path) {
                _ = try files.replaceItemAt(pair.destination, withItemAt: pair.temporary)
            } else {
                try files.moveItem(at: pair.temporary, to: pair.destination)
            }
        } catch {
            try? files.removeItem(at: pair.temporary)
            notice("无法保存导出文件", error.localizedDescription)
        }
    }

    func download(_ download: WKDownload, didFailWithError error: Error, resumeData: Data?) {
        guard let pair = downloads.removeValue(forKey: ObjectIdentifier(download)) else { return }
        try? FileManager.default.removeItem(at: pair.temporary)
        notice("导出失败", error.localizedDescription)
    }
}
