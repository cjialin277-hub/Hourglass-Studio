import Foundation
import SwiftUI
import AppKit
import AVKit
import Security

@main @MainActor enum Deep143 {
    static let output=URL(fileURLWithPath:Package.env["ORYN_IMAGES"]!)
    static func spin(_ seconds:Double) {
        RunLoop.current.run(until:Date().addingTimeInterval(seconds))
    }
    static func wait(_ seconds:Double=20,until test:()->Bool) {
        let end=Date().addingTimeInterval(seconds)
        while Date()<end && !test(){spin(0.12)}
        precondition(test(),"condition failed after \(seconds) seconds")
    }
    static func capture<Content:View>(_ pane:Content,_ name:String,_ width:Int,_ height:Int) throws {
        let view=NSHostingView(rootView:pane.background(Color.white).environment(\.colorScheme,.light))
        view.sizingOptions=[];view.frame=NSRect(x:0,y:0,width:width,height:height)
        let panel=NSWindow(contentRect:view.frame,styleMask:[.borderless],backing:.buffered,defer:false)
        panel.contentView=view;panel.orderFront(nil)
        defer{panel.orderOut(nil)}
        spin(0.5)
        view.layoutSubtreeIfNeeded()
        let rep=view.bitmapImageRepForCachingDisplay(in:view.bounds)!
        view.cacheDisplay(in:view.bounds,to:rep)
        try rep.representation(using:.png,properties:[:])!.write(to:output.appendingPathComponent(name+".png"))
        print("PNG",name);fflush(stdout)
    }
    static func main() throws {
        signal(SIGPIPE,SIG_IGN)
        let root=Package.home
        guard Package.env["ORYN_ISOLATED_PATH"]=="1",root.path==Package.env["ORYN_WORKSPACE"],root.lastPathComponent=="root" else{exit(64)}
        let url=output.deletingLastPathComponent().appendingPathComponent(UUID().uuidString+".keychain")
        var keychain:SecKeychain?
        let pass=UUID().uuidString
        let rc=SecKeychainCreate(url.path,UInt32(pass.utf8.count),pass,false,nil,&keychain)
        guard rc==errSecSuccess,let chain=keychain else{exit(2)}
        Direct.Vault.fixture=Direct.Vault(testService:"studio.oryn.test."+UUID().uuidString,chain:chain)
        defer{Portal.close();Direct.Vault.fixture=nil;SecKeychainDelete(chain)}
        NSApplication.shared.setActivationPolicy(.accessory)
        let sandbox=root.deletingLastPathComponent()
        guard Package.resources.path==sandbox.appendingPathComponent("Oryn.app/Contents/Resources").path,
              Bundle.main.bundleIdentifier=="studio.oryn.channel.preview.b145",
              CommandLine.arguments.first?.hasSuffix("/Check")==true,
              root.path.hasPrefix("/private/tmp/") || root.path.hasPrefix("/private/var/folders/") else{exit(64)}
        let store=RecipeStore(root:root)
        let video=root.appendingPathComponent("物理实验.mp4"),subs=root.appendingPathComponent("实验.srt")
        let tool=Process()
        tool.executableURL=Package.helpers.appendingPathComponent("ffmpeg")
        tool.arguments=["-nostdin","-loglevel","error","-f","lavfi","-i","testsrc2=size=480x270:rate=15:duration=6",
                        "-an","-threads","2","-c:v","libx264","-pix_fmt","yuv420p",video.path]
        try tool.run();tool.waitUntilExit();precondition(tool.terminationStatus==0)
        try "1\n00:00:00,000 --> 00:00:04,000\n镜头穿过一束光，观察色散。\n".write(to:subs,atomically:true,encoding:.utf8)
        let deep=DeepStyleModel()
        deep.add([video,video]);precondition(deep.items.count==1)
        deep.add(["2.mp4","3.mov","4.m4v"].map{root.appendingPathComponent($0)})
        precondition(deep.items.count==1)
        deep.items[0].start="NaN";precondition((try? deep.items[0].request())==nil)
        deep.items[0].start="3";deep.items[0].end="1";precondition((try? deep.items[0].request())==nil)
        deep.items[0].start="0";deep.items[0].end="6"
        deep.items[0].wantClip=true;deep.items[0].subtitle=subs
        deep.measure();wait(120){!deep.busy}
        guard let result=deep.current else{fatalError(deep.note)}
        precondition(!result.excerpt.isEmpty && result.clip != nil && result.bytes>0 && result.clipBytes>0)
        precondition(deep.consent==nil && !deep.includeExcerpt && !deep.includeClip)
        let model=StyleCloneModel(theme:result.theme)
        precondition(model.issue==nil && model.isPack)
        deep.review(store)
        precondition(deep.consent?.total==result.bytes && deep.consent?.includeClip==false)
        deep.consent=nil
        deep.engine="api";deep.review(store);precondition(deep.consent==nil)
        deep.engine="agy";deep.includeExcerpt=true;deep.includeClip=true
        try capture(StyleCloneSheet(store:store,model:model,deep:deep,tab:1),"deep",940,665)
        deep.review(store)
        guard let once=deep.consent else{fatalError("consent expected")}
        precondition(once.total==result.bytes+result.clipBytes+result.excerpt.utf8.count)
        precondition(once.request["previewDigest"] as? String==result.previewDigest && once.request["token"] as? String==result.token)
        let requestText=String(decoding:try JSONSerialization.data(withJSONObject:once.request),as:UTF8.self)
        precondition(!requestText.contains("物理实验") && !requestText.contains("_apiKey") && !requestText.contains(result.excerpt))
        deep.consent=nil
        deep.send(once) // A dismissed consent cannot send anything.
        precondition(!deep.busy && deep.current?.id==result.id)
        try capture(AuthorizationPanel(item:once,decline:{},confirm:{}),"consent",735,610)
        model.field("videoPromptPrefix","").wrappedValue="柔光下的光学实验"
        precondition((model.theme["director"] as? JSON)?["videoPromptPrefix"] as? String=="柔光下的光学实验")
        model.field("codeSceneHint","","director").wrappedValue="蓝图和矢量光路"
        precondition(model.theme["codeSceneHint"] as? String=="蓝图和矢量光路")
        var primary=model.theme
        primary["id"]="style_preserve"
        primary["palette"]=["ink":"#113322"]
        primary["motion"]=["cutPace":"fixture"]
        deep.visual=false;deep.rhythm=true;deep.director=false
        let blend=deep.combined(primary)!
        precondition(blend["id"] as? String=="style_preserve" && (blend["palette"] as? JSON)?["ink"] as? String=="#113322")
        precondition((blend["motion"] as? JSON)?["cutPace"] as? String != "fixture" && blend["codeSceneHint"] as? String=="蓝图和矢量光路")
        model.topic="雨后天空为什么出现彩虹"
        try capture(StyleCloneSheet(store:store,model:model,deep:deep,tab:2),"editor",940,665)
        model.save(store,apply:false){}
        wait{!model.working}
        precondition(model.saved,model.note)
        var cached=model.theme
        cached["revision"]=4
        cached["exemplars"]=[["id":"ex_archived"]]
        deep.visual=true;deep.rhythm=true;deep.director=true
        let merged=deep.combined(cached)!
        precondition(merged["revision"] as? Int==4 && (merged["exemplars"] as? [JSON])?.first?["id"] as? String=="ex_archived")
        model.adoptMeasurement(result.theme)
        precondition(!model.saved && model.id != cached["id"] as? String)
        precondition(StyleCloneModel.menuTitle(model.theme) != StyleCloneModel.menuTitle(cached))
        print("PASS same-ID cached merge preserved active revision and exemplars, independent ID")
        print("PASS real Swift+Python measurement, local save, three-file cap, group merge, consent binding, rejected stale confirmation",result.sheets.count,"sheets",once.total,"bytes");fflush(stdout)
        try checkIsolation(deep:deep,store:store)
    }
    // Only the test harness's disposable .app copy receives this deterministic Python process.
    static func checkIsolation(deep:DeepStyleModel,store:RecipeStore)throws {
        let script=Package.resources.appendingPathComponent("production.py")
        let original=try Data(contentsOf:script)
        defer{try! original.write(to:script,options:.atomic)}
        let fake="""
        import os,sys,time,signal,json,subprocess,pathlib
        payload=json.loads(sys.stdin.readline())
        root=pathlib.Path(sys.argv[1])
        if payload["op"]=="styleAnalyze":
            if payload['action']=='capability':
                assert payload['recipe']['_apiKey']=='fixture' and payload['confirmed']
                assert 'token' not in payload and 'path' not in payload
                ok = False if payload['recipe']['model']=='text' else True if payload['probe'] else None
                print(json.dumps({"value":{"vision":ok,"message":"fixture"}}))
            elif payload['action']=='enhance':
                assert payload['recipe']['engine']=='agy'
                with open(root/'calls','a') as f:f.write('1')
                print(json.dumps({"value":{"fallback":True,"theme":{"schemaVersion":2,"director":{"visualMetaphorStyle":"stale"}},"note":"simulated failure"}}))
            else:
                child=subprocess.Popen(['/bin/sleep','15'])
                signal.signal(signal.SIGTERM,signal.SIG_IGN)
                (root/'active').write_text(str(os.getpid())+" "+str(child.pid))
                time.sleep(15)
        elif payload['op']=='styleClone':
            (root/'preview').touch()
            time.sleep(1.8)
            print('{"ok":true}')
        else:print('{"ok":true}')
        """
        try fake.write(to:script,atomically:true,encoding:.utf8)
        let result=deep.current?.id
        deep.items[0].result?.theme["director"]=["visualMetaphorStyle":"手改导演文法"]
        deep.review(store)
        let ticket=deep.consent!
        deep.send(ticket);deep.send(ticket)
        wait{!deep.busy};deep.send(ticket)
        let count=try String(contentsOf:Package.home.appendingPathComponent("calls"))
        precondition(count=="1" && deep.note=="simulated failure" && deep.current?.id==result && !deep.busy)
        precondition((deep.current?.theme["director"] as? JSON)?["visualMetaphorStyle"] as? String=="手改导演文法")
        print("PASS failed enhancement preserved user-edited direction")
        store.draft.service="OpenAI"
        try Direct.Vault().store("fixture",deep.endpoint(store))
        deep.engine="api";deep.apiModel="text"
        deep.detect(store,probe:false);wait{!deep.busy}
        precondition(deep.supports==false && !deep.ready(store))
        deep.detect(store,probe:true);precondition(!deep.busy)
        deep.apiModel="vision"
        precondition(!deep.tested(store))
        deep.detect(store,probe:false);wait{!deep.busy}
        precondition(deep.supports==nil && deep.tested(store) && !deep.ready(store))
        deep.detect(store,probe:true);wait{!deep.busy}
        precondition(deep.ready(store))
        deep.review(store)
        precondition(deep.consent?.includeClip==false && deep.consent?.base==Direct.urls[0])
        deep.consent=nil
        deep.apiModel="other";precondition(!deep.ready(store))
        deep.measure()
        var preview=false
        Portal.submit(["op":"styleClone","action":"preview"]){reply in preview=reply["ok"] as? Bool==true}
        let marker=Package.home.appendingPathComponent("active")
        wait(3){FileManager.default.fileExists(atPath:marker.path) && FileManager.default.fileExists(atPath:Package.home.appendingPathComponent("preview").path)}
        let ids=try String(contentsOf:marker).split(separator:" ").compactMap{Int32($0)}
        precondition(ids.count==2 && ids.allSatisfy{kill($0,0)==0})
        var feedback=false
        Portal.submit(["op":"feedback"]){reply in feedback=reply["ok"] as? Bool==true}
        wait(1){feedback}
        precondition(!preview && deep.busy)
        let start=ProcessInfo.processInfo.systemUptime
        deep.cancel()
        func elapsed()->Double { (ProcessInfo.processInfo.systemUptime-start)*1000 }
        while elapsed()<500 && ids.contains(where:{kill($0,0)==0}){spin(0.01)}
        let ms=elapsed()
        precondition(ms<500 && !deep.busy && deep.current?.id==result,"cancel took \(ms) ms")
        wait(4){preview}
        print("PASS isolated CLI failure, no duplicate, feedback concurrent, cancelled worker and child in",Int(ms),"ms")
    }
}
