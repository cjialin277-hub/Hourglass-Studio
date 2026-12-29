import SwiftUI
import AppKit
import Darwin

enum Package {
    static let resources=Bundle.main.resourceURL!
    static let helpers=resources.deletingLastPathComponent().appendingPathComponent("Helpers")
    static let python=resources.appendingPathComponent("Python/bin/python3.11").path
    static var env:[String:String] {
        var result=ProcessInfo.processInfo.environment
        result["PATH"]=searchPath(result)
        result["SSL_CERT_FILE"]="/etc/ssl/cert.pem"
        result.removeValue(forKey:"SSL_CERT_DIR")
        return result
    }
    static func searchPath(_ raw:[String:String])->String {
        let home=raw["HOME"] ?? NSHomeDirectory()
        var paths=[helpers.path]+(raw["PATH"] ?? "/usr/bin:/bin").split(separator:":").map(String.init)
        if raw["ORYN_ISOLATED_PATH"] != "1"{
            paths+=["/opt/homebrew/bin","/usr/local/bin"]
            paths+=[".local/bin",".opencode/bin",".volta/bin",".bun/bin",".npm-global/bin"].map{home+"/"+$0}
        }
        var used=Set<String>()
        return paths.filter{$0.hasPrefix("/") && used.insert($0).inserted}.joined(separator:":")
    }
    static func normalized(_ raw:String)->URL{
        WorkspacePath.normalized(raw)
    }
    static let selection="OrynMigratedWorkspace137"
    static var selectedPath:String?{UserDefaults.standard.string(forKey:selection)}
    static let home:URL = {
        if let root=env["ORYN_WORKSPACE"]{return normalized(root.hasPrefix("/") ? root:"/")}
        if let path=selectedPath,validMigrated(path){return normalized(path)}
        return FileManager.default.homeDirectoryForCurrentUser.appendingPathComponent("Library/Application Support/Oryn 2.2.0 Preview 145")
    }()
    static func validMigrated(_ raw:String)->Bool{
        let u=normalized(raw)
        guard raw.hasPrefix("/"),WorkspacePath.resolved(u).path==u.path,
              !(u.path+"/").lowercased().contains("/library/application support/hourglass studio/") else{return false}
        func ordinary(_ name:String)->Bool{
            let file=u.appendingPathComponent(name)
            return WorkspacePath.resolved(file).path==file.path && (try? file.resourceValues(forKeys:[.isRegularFileKey]).isRegularFile)==true
        }
        guard ordinary("OrynArchive-132/summary.json"),ordinary("VidMuse/Production/control/jobs.sqlite3"),
              !FileManager.default.fileExists(atPath:u.appendingPathComponent("OrynArchive-132/.oryn-migrating").path),
              let data=try? Data(contentsOf:u.appendingPathComponent("OrynArchive-132/summary.json")),
              let result=try? JSONSerialization.jsonObject(with:data) as? JSON else{return false}
        return result["history"] is Int && result["before"] is Int && result["after"] is Int
    }
    static func args(_ dir:String)->[String]{ ["-ISBu",resources.appendingPathComponent("production.py").path,dir] }
}
@main
struct Entry {
    static func main(){
        signal(SIGPIPE,SIG_IGN)
        if CommandLine.arguments.count==3 && CommandLine.arguments[1]=="--job" {
            let p=Process()
            p.executableURL=URL(fileURLWithPath:Package.python)
            p.arguments=Package.args(CommandLine.arguments[2])
            p.environment=Package.env
            do{try p.run();p.waitUntilExit();exit(p.terminationStatus)}catch{exit(70)}
        }
        let workspace=Package.home
        guard workspace.path != "/",!workspace.pathComponents.contains(".."),WorkspacePath.resolved(workspace).path==workspace.path,
              !(workspace.path+"/").lowercased().contains("/library/application support/hourglass studio/") else{exit(64)}
        let app=NSApplication.shared
        let delegate=Desktop()
        app.delegate=delegate
        app.setActivationPolicy(Performance.measuring ? .accessory:.regular)
        withExtendedLifetime(delegate){app.run()}
    }
}
final class Desktop:NSObject,NSApplicationDelegate {
    var window:NSWindow!
    private var model:ChannelModel?
    func applicationDidFinishLaunching(_ notification:Notification) {
        installMenus()
        Portal.warm()
        let rect=NSRect(x:0,y:0,width:1260,height:820)
        window=NSWindow(contentRect:rect,styleMask:[.titled,.closable,.miniaturizable,.resizable,.fullSizeContentView],backing:.buffered,defer:false)
        window.appearance=NSAppearance(named:.aqua)
        window.title="Oryn · 频道生产"
        window.titlebarAppearsTransparent=true
        window.titleVisibility = .hidden
        window.isReleasedWhenClosed=false
        window.minSize=NSSize(width:1000,height:680)
        let channel=ChannelModel();model=channel
        let view=NSHostingView(rootView:Studio(m:channel))
        view.sizingOptions=[]
        view.frame=rect
        window.contentView=view
        window.center()
        if Performance.measuring {window.orderFront(nil);Performance.idle();return}
        window.makeKeyAndOrderFront(nil)
        NSApp.activate()
    }
    let label="Oryn"
    @objc func bring(){window.makeKeyAndOrderFront(nil);NSApp.activate()}
    @objc func refresh(){NotificationCenter.default.post(name:NSNotification.Name("ReloadShelf"),object:nil)}
    func applicationWillTerminate(_ notification:Notification){
        if let canvas=model?.canvas {
            canvas.flush()
            let end=Date().addingTimeInterval(3)
            while canvas.saving && Date()<end {RunLoop.current.run(until:Date().addingTimeInterval(0.05))}
        }
        Portal.close()
    }
    func applicationShouldTerminateAfterLastWindowClosed(_ sender:NSApplication)->Bool {true}
    func installMenus(){
        let bar=NSMenu()
        func group(_ name:String)->NSMenu{
            let i=NSMenuItem();bar.addItem(i);let menu=NSMenu(title:name);i.submenu=menu;return menu
        }
        let main=group(label)
        main.addItem(withTitle:"关于"+label,action:#selector(NSApp.orderFrontStandardAboutPanel(_:)),keyEquivalent:"")
        main.addItem(withTitle:"隐藏"+label,action:#selector(NSApp.hide(_:)),keyEquivalent:"h")
        main.addItem(withTitle:"退出"+label,action:#selector(NSApp.terminate(_:)),keyEquivalent:"q")
        let edit=group("编辑")
        for (a,b,c) in [("撤销","undo:","z"),("剪切","cut:","x"),("复制","copy:","c"),("粘贴","paste:","v"),("全选","selectAll:","a")] {edit.addItem(withTitle:a,action:Selector(b),keyEquivalent:c)}
        let w=group("窗口")
        w.addItem(withTitle:"打开频道",action:#selector(bring),keyEquivalent:"1").target=self
        w.addItem(withTitle:"刷新成片",action:#selector(refresh),keyEquivalent:"r").target=self
        w.addItem(withTitle:"最小化",action:#selector(NSWindow.performMiniaturize(_:)),keyEquivalent:"m")
        w.addItem(withTitle:"关闭窗口",action:#selector(NSWindow.performClose(_:)),keyEquivalent:"w")
        NSApp.mainMenu=bar
    }
}
