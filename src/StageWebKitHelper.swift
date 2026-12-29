#if ORYN_STAGE_WEBKIT
import JavaScriptCore
import AppKit
import ImageIO
import WebKit
import Foundation
private typealias Object = [String: Any]
private struct Rejected: Error, CustomStringConvertible {
    let description: String
    init(_ message: String) { description = message }
}
private func check(_ condition: Bool, _ message: String = "无效的离线绘制数据") throws {
    if !condition { throw Rejected(message) }
}
private func regular(_ url: URL, _ limit: Int) throws -> Data {
    let attr = try url.resourceValues(forKeys: [.isRegularFileKey, .isSymbolicLinkKey, .fileSizeKey])
    try check(attr.isRegularFile == true && attr.isSymbolicLink == false && (attr.fileSize ?? Int.max) <= limit)
    let data = try Data(contentsOf: url)
    try check(data.count <= limit)
    return data
}
private func object(_ data: Data) throws -> Object {
    guard let obj = try JSONSerialization.jsonObject(with: data) as? Object else { throw Rejected("缺少对象") }
    return obj
}

// Code is parsed in an isolated JSContext before the nonpersistent WebKit page
// receives the restricted scene. The payload is always passed as data.
private func program(_ input:Object) throws -> String {
    guard let root=Bundle.main.executableURL?.deletingLastPathComponent() else { throw Rejected("缺少舞台") }
    let assets = root.lastPathComponent == "Helpers" ? root.deletingLastPathComponent().appendingPathComponent("Resources/looks") : root.appendingPathComponent("looks")
    func read(_ name:String) throws -> String {
        let data=try regular(assets.appendingPathComponent(name),2_000_000)
        guard let text=String(data:data,encoding:.utf8) else { throw Rejected("无效的舞台资源") }
        return text
    }
    let stage=try read("orynStageKit22.mjs").replacingOccurrences(of:"export function ",with:"function ")
    let backdrop="""
    if(payload.backdropImage!==undefined) {
        const image=new Image()
        image.src="data:image/jpeg;base64," + payload.backdropImage
        await image.decode()
        delete payload.backdropImage
        payload.image30=image
    }
    """
    guard let src=input["source"] as? String,!src.isEmpty else {
        return backdrop+"\n"+stage+"\ninstall22(payload,quick22)"
    }
    guard src.utf8.count <= 256*1024,let js=JSContext()
        else {throw Rejected("场景过长或缺少台词")}
    let parser=try read("parser110.cjs")
    let policy=try read("guard22.mjs")
    func part(_ key:String)throws->String {
        guard let a=policy.range(of:"// BEGIN "+key+"\n"),let b=policy.range(of:"// END "+key),a.upperBound<b.lowerBound else{throw Rejected("校验协议不完整")}
        return String(policy[a.upperBound..<b.lowerBound])
    }
    guard let pathStart=stage.range(of:"// BEGIN PATH30"),let pathEnd=stage.range(of:"// END PATH30") else {throw Rejected("缺少矢量路径校验")}
    let pathParser=String(stage[pathStart.upperBound..<pathEnd.lowerBound])
    let program=try pathParser+"\nconst exports={};(function(exports){\n"+parser+"\n})(exports);\nconst parse=exports.parse;\n"+part("PORTABLE")+"\nprepareScene22"
    guard let validate=js.evaluateScript(program),js.exception==nil,
          let result=validate.call(withArguments:[src]),js.exception==nil,result.isString,let body=result.toString() else{
        throw Rejected(String((js.exception?.toString() ?? "单镜语法检查未通过").prefix(180)))
    }
    // ECMAScript disallows binding eval in a strict parameter list. It is
    // shadowed in the enclosing scope. Scene and factory are strictly scoped.
    let launch="""
    const safeMath=Object.create(null)
    for(const name of Object.getOwnPropertyNames(Math)) if(name!=='random')
        Object.defineProperty(safeMath,name,{value:Math[name]})
    const scene22=(function(eval) {
        return (function(Math,window,document,globalThis,self,fetch,XMLHttpRequest,WebSocket,EventSource,Function,webkit,
            localStorage,sessionStorage,indexedDB,navigator,location,parent,top,frames,postMessage,setTimeout,setInterval,require) {
            "use strict";
            \(body)
            return createScene
        })(Object.freeze(safeMath))
    })(undefined)
    install22(payload,scene22)
    """
    return backdrop+"\n"+stage+"\n"+launch
}
@MainActor private final class Stage: NSObject, WKNavigationDelegate, WKScriptMessageHandler {
    private var page: WKWebView?
    private var initial = true
    private var loaded: CheckedContinuation<Void, Error>?
    private var deniedNavigation = 0
    private var cspMessages = 0
    private var cspEvents = 0
    private var resources = 0
    // The message port and the DOM event observe the same CSP event.
    var blocked: Int { deniedNavigation + max(cspMessages,cspEvents) }
    var persistent: Bool { page?.configuration.websiteDataStore.isPersistent ?? true }
    private var failed = false
    private static let html = """
    <!doctype html><meta http-equiv="Content-Security-Policy" content="default-src 'none'; img-src data:; base-uri 'none'; form-action 'none'">
    """
    func webView(_ webView: WKWebView, decidePolicyFor action: WKNavigationAction, decisionHandler: @escaping (WKNavigationActionPolicy)->Void) {
        if initial, action.targetFrame?.isMainFrame == true, action.request.url?.absoluteString == "about:blank" {
            initial = false
            decisionHandler(.allow)
        } else {
            deniedNavigation += 1
            decisionHandler(.cancel)
        }
    }
    func webView(_ webView: WKWebView, didFinish navigation: WKNavigation!) {
        let pending = loaded; loaded = nil
        pending?.resume(returning: ())
    }
    private func reject() {
        failed = true
        let pending = loaded; loaded = nil
        pending?.resume(throwing:Rejected("离屏页面加载失败"))
    }
    func webView(_ webView: WKWebView, didFail navigation: WKNavigation!, withError error: Error) { reject() }
    func webView(_ webView: WKWebView, didFailProvisionalNavigation navigation: WKNavigation!, withError error: Error) { reject() }
    func webViewWebContentProcessDidTerminate(_ webView: WKWebView) { reject() }
    func userContentController(_ controller: WKUserContentController,didReceive message: WKScriptMessage) {
        cspMessages += 1
    }
    func dispose() {
        page?.stopLoading()
        page?.navigationDelegate = nil
        page?.configuration.userContentController.removeScriptMessageHandler(forName:"blocked")
        page = nil
    }
    func call<T>(_ body: String, _ args: Object = [:]) async throws -> T {
        guard let p = page, !failed else { throw Rejected("离屏绘制进程已关闭") }
        let watchdog=DispatchWorkItem {
            FileHandle.standardError.write(Data("Stage: 单帧超时，已终止此镜\n".utf8))
            exit(124)
        }
        DispatchQueue.main.asyncAfter(deadline:.now()+5,execute:watchdog)
        defer {watchdog.cancel()}
        let value = try await p.callAsyncJavaScript(body, arguments:args,in:nil,contentWorld:.page)
        guard let result = value as? T else { throw Rejected("无效的画帧回执") }
        return result
    }
    func start() async throws {
        let cfg = WKWebViewConfiguration()
        cfg.websiteDataStore = .nonPersistent()
        cfg.preferences.inactiveSchedulingPolicy = .none
        cfg.preferences.javaScriptCanOpenWindowsAutomatically = false
        cfg.allowsAirPlayForMediaPlayback = false
        cfg.userContentController.add(self,name:"blocked")
        let p = WKWebView(frame:CGRect(x:0,y:0,width:64,height:64),configuration:cfg)
        p.navigationDelegate = self
        page = p
        try await withCheckedThrowingContinuation { (cont: CheckedContinuation<Void,Error>) in
            loaded = cont
            p.loadHTMLString(Self.html,baseURL:nil)
        }
        try check(!initial && p.url?.absoluteString == "about:blank" && !p.configuration.websiteDataStore.isPersistent, "非临时页面")
        // Pass payload via structured arguments, never splice it into JS.
        let setup = """
        window.blockedCount = 0
        document.addEventListener('securitypolicyviolation', () => {
            window.blockedCount++
            window.webkit.messageHandlers.blocked.postMessage(1)
        })
        const original = HTMLCanvasElement.prototype.getContext
        HTMLCanvasElement.prototype.getContext = function(k, opts) {
            if(k!=='2d')throw Error('Canvas 2D only')
            return original.call(this, k, {...opts, colorSpace:'srgb'})
        }
        """
        let _: Bool = try await call(setup + "\nreturn true")
    }
    func offline() async throws {
        let observed:[Int] = try await call("""
            await new Promise(r=>setTimeout(r,0))
            return [window.blockedCount,performance.getEntriesByType('resource').filter(r=>/^https?:|^wss?:/i.test(r.name)).length]
            """)
        try check(observed.count==2 && observed.allSatisfy{$0>=0})
        cspEvents=max(cspEvents,observed[0]);resources=max(resources,observed[1])
        try check(blocked == 0 && resources == 0 && !persistent && !failed,
                  "离线门禁拒收 blockedRequests=\(blocked) navigation=\(deniedNavigation) csp=\(cspEvents) messages=\(cspMessages) resources=\(resources)")
    }
}
@main private struct Main {
    @MainActor static func main() {
        let app = NSApplication.shared
        app.setActivationPolicy(.prohibited)
        guard app.activationPolicy() == .prohibited else { exit(2) }
        umask(0o077)
        let parent = getppid()
        do {

            let view=Stage()
            let input=try object(FileHandle.standardInput.readDataToEndOfFile())
            guard let n=input["frames"] as? Int,(1...36_000).contains(n),
                  let width=input["width"] as? Int, let height=input["height"] as? Int,
                  (width == 1920 && height == 1080) || (width == 1080 && height == 1920)
            else { throw Rejected("无效的画幅或帧数") }
            // Never open scene-supplied paths. Inspect size before any bitmap decode.
            if let raw=input["backdropImage"] {
                guard input["layoutMode"] as? String == "media_overlay",
                      let encoded=raw as? String, encoded.utf8.count <= 11_184_812,
                      let data=Data(base64Encoded:encoded), data.count <= 8*1024*1024,
                      let src=CGImageSourceCreateWithData(data as CFData,nil),
                      CGImageSourceGetType(src) as String? == "public.jpeg",
                      let meta=CGImageSourceCopyPropertiesAtIndex(src,0,nil) as? [CFString:Any],
                      let w=meta[kCGImagePropertyPixelWidth] as? Int, (1...8192).contains(w),
                      let h=meta[kCGImagePropertyPixelHeight] as? Int, (1...8192).contains(h),
                      w*h<=25_000_000 else { throw Rejected("无效的 JPEG 底图") }
            }
            let code=try program(input)
            let timer=DispatchSource.makeTimerSource(queue:.main)
            timer.schedule(deadline:.now(),repeating:.milliseconds(250))
            timer.setEventHandler { if getppid() != parent {view.dispose(); exit(124)} }
            timer.resume()
            Task { @MainActor in
                do {
                    try await view.start()
                    let _: Bool=try await view.call(code+"\nreturn true",["payload":input])
                    for i in stride(from:0,to:n,by:4) {
                        let images:[String]=try await view.call("return Array.from({length:count},(_,j)=>frame22(i+j))",["i":i,"count":min(n-i,4)])
                        for encoded in images {
                            guard let bytes=Data(base64Encoded:encoded), bytes.count>500 else {throw Rejected("空帧")}
                            try FileHandle.standardOutput.write(contentsOf:bytes)
                        }
                    }
                    try await view.offline()
                    view.dispose()
                    exit(0)
                } catch {
                    view.dispose()
                    let detail = (error as NSError).userInfo["WKJavaScriptExceptionMessage"] as? String
                    let message = (error as? Rejected)?.description ?? detail ?? error.localizedDescription
                    FileHandle.standardError.write(Data(("Stage: "+message.prefix(240)+"\n").utf8))
                    exit(1)
                }
            }
            withExtendedLifetime(timer) { RunLoop.main.run() }
        } catch {
            FileHandle.standardError.write(Data(("Stage: \(error)\n").utf8)); exit(1)
        }
    }
}
#endif
