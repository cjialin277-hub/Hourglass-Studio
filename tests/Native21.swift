import Foundation
import SwiftUI
import AppKit
import AVKit
import Security

@main @MainActor enum Native21 {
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
        spin(name=="feedback" ? 1.7 : 0.55)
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
        let m=ChannelModel(),r=m.recipes
        wait {m.ready}
        precondition(r.createChannel(clone:true))
        r.channel="微观实验室"
        precondition(r.createTemplate(clone:true))
        r.template.name="硬件拆解 · 结构版"
        r.template.persona="用一线工程师的口吻，让听众跟着实验推理。"
        r.template.rhythm="一镜一句，先展示现象再解释。"
        r.template.fixedOpening="芯片里的热从哪里来？"
        r.template.fixedClosing="下次试试把散热片拿在手上。"
        r.template.forbiddenWords=["众所周知","总而言之"]
        r.template.blocks=[CopyBlock(name:"问题",pattern:"提出反常现象",mustHave:"具体对象",preferredTrack:"card"),CopyBlock(name:"机制",pattern:"从开关到温升",mustHave:"电荷移动",preferredTrack:"code",shots:3),CopyBlock(name:"比较",pattern:"材料的热阻",mustHave:"接触面积",preferredTrack:"card"),CopyBlock(name:"结论",pattern:"落到体验",mustHave:"可验证判断",preferredTrack:"card")]
        r.toggleLock()
        precondition(r.save() && r.template.locked)
        m.topics=sampleTopics
        try capture(TemplateSheet(store:r),"locked",730,650)
        try capture(Studio(m:m),"studio",1260,820)
        let sample=output.deletingLastPathComponent().deletingLastPathComponent().appendingPathComponent("looks/dark.json")
        if FileManager.default.fileExists(atPath:sample.path){
            let j=try JSONSerialization.jsonObject(with:Data(contentsOf:sample)) as! JSON
            var theme=j["theme"] as! JSON
            let id=theme["id"] as! String
            let dir=root.appendingPathComponent("Styles",isDirectory:true)
            try FileManager.default.createDirectory(at:dir,withIntermediateDirectories:true)
            let thumbs=dir.appendingPathComponent(id+"/thumbs",isDirectory:true)
            try FileManager.default.createDirectory(at:thumbs,withIntermediateDirectories:true)
            theme["thumbs"]=try (theme["thumbs"] as! [String]).map{path -> String in
                let url=URL(fileURLWithPath:path),dest=thumbs.appendingPathComponent(url.lastPathComponent)
                try FileManager.default.copyItem(at:url,to:dest)
                return dest.path
            }
            try JSONSerialization.data(withJSONObject:theme).write(to:dir.appendingPathComponent(id+".json"))
            precondition(r.applyStyle(id))
            let loaded=RecipeStore(root:root)
            precondition(loaded.styleId==id && loaded.recipe["customTheme"] != nil)
            loaded.useBuiltin("apple_white_lab")
            precondition(loaded.recipe["customTheme"]==nil)
            print("PASS style applied, persisted and removable; built-in no carryover")
            let look=StyleCloneModel(theme:theme,preview:URL(fileURLWithPath:j["preview"] as! String))
            wait {look.poster != nil}
            precondition(!look.samples.isEmpty)
            try capture(StyleCloneSheet(store:r,model:look),"style",940,665)
        }
        let key=UUID().uuidString
        try Direct.Vault().store(key,Direct.tikhubService)
        let storedKey=try Direct.monitorKey(interactive:true)
        precondition(storedKey==key)
        try Direct.Vault().remove(Direct.tikhubService)
        let removedKey=try Direct.monitorKey(interactive:false)
        precondition(removedKey==nil)
        print("PASS TikHub temporary keychain round-trip and removal")
        wait{!m.monitor.working && m.monitor.routes.count>60}
        for (label,query,route) in [("芯片与算力","先进制程","bilibili.search"),("科技前沿","量子计算","xiaohongshu.search"),("开源工具","开源","reddit.search")] {
            let source:JSON=["label":label,"routeId":route,"enabled":false,"query":query,"intervalMinutes":30,
                             "includeKeywords":["芯片","开源"],"excludeKeywords":["招聘"],"autoEnqueue":true]
            m.monitor.perform("save",["source":source])
            wait{!m.monitor.working}
        }
        precondition(m.monitor.sources.count==3)
        m.monitor.perform("route",["route":["routeId":"newplat.search","platform":"newplat","platformLabel":"实验频道","mode":"search","modeLabel":"关键词","method":"GET","path":"/api/v1/newplat/feed","queryParam":"q"]])
        wait{!m.monitor.working}
        precondition(m.monitor.routes.contains{$0["platform"] as? String=="newplat"})
        try capture(MonitorPane(m:m),"monitor",990,680)
        try capture(MonitorPane(m:m,tab:3),"routes",990,680)
        print("PASS native route registration",m.monitor.routes.count)
        m.storeTopics()
        let current=m.topics
        try (current+"\n巡检样题 | 新能源电池").write(to:m.topicURL,atomically:true,encoding:.utf8)
        m.topics=current+"\n手录题 | 量子芯片"
        m.mergeMonitor()
        precondition(m.topics.contains("巡检样题") && m.topics.contains("手录题"))
        let csv="title,platform,views,hookRetention,completionRate,copyId\n芯片封装,YouTube,11000,43,56,tech\n芯片制程,YouTube,9600,46,61,tech\n芯片散热,YouTube,8300,37,63,tech\n风扇转速,YouTube,1300,39,46,product\n电池循环,YouTube,850,44,38,product\n液冷管路,YouTube,400,35,41,product"
        var loaded=false
        Portal.submit(["op":"feedback","channelId":r.channelId,"action":"import","text":csv,"format":"csv"]){reply in
            if let result=reply["value"] as? JSON,result["imported"] as? Int==6{loaded=true}
            else{print(reply);fflush(stdout)}
        }
        wait{loaded}
        try capture(FeedbackSheet(m:m),"feedback",900,610)
        print("PASS native CSV import with six samples, concurrent pool merge")
        precondition(r.createChannel())
        r.channel="光学观察"
        precondition(r.save())
        wait{m.ready && !m.monitor.working}
        m.topics="光纤怎样传递信号？\n海水为什么是蓝色？\n棱镜怎样分解白光？\n彩虹如何形成？\n第五个选题只留在池中"
        m.storeTopics()
        precondition(m.autoTarget==4 && m.cruiseMode==0)
        try capture(Studio(m:m),"automation",1260,820)
        m.start()
        wait{m.automating && m.message.isEmpty}
        spin(1.9)
        try capture(Studio(m:m),"producing",1260,820)
        wait(200){!m.busy && m.pending.count==4}
        precondition(!m.automating && m.message.isEmpty && !m.files.contains{$0.title.contains("第五个")})
        print("PASS native automation started and stopped at 4/4 pending",m.status);fflush(stdout)
        try capture(Studio(m:m),"delivery",1260,820)
        let scene=output.deletingLastPathComponent().deletingLastPathComponent().appendingPathComponent("scene")
        if FileManager.default.fileExists(atPath:scene.appendingPathComponent("report.json").path){
            let details=try JSONSerialization.jsonObject(with:Data(contentsOf:scene.appendingPathComponent("report.json"))) as! JSON
            let bid=details["board"] as! String
            let home=root.appendingPathComponent("Canvas",isDirectory:true)
            try FileManager.default.createDirectory(at:home,withIntermediateDirectories:true)
            try FileManager.default.copyItem(at:scene.appendingPathComponent("root/Canvas/"+bid),to:home.appendingPathComponent(bid))
            let canvas=m.canvas
            m.navigate(3)
            canvas.attach(m,boardId:bid)
            wait {canvas.boardId==bid && !canvas.busy}
            precondition(canvas.nodes.count==9 && canvas.edges.count==11)
            canvas.viewport=CGSize(width:1090,height:660)
            canvas.fit()
            canvas.pick("both")
            canvas.flush()
            wait{!canvas.saving && !canvas.busy}
            try capture(Studio(m:m),"canvas",1530,950)
            canvas.pick("final")
            canvas.run("final")
            wait(100){!canvas.busy}
            print("Canvas",canvas.current?.state ?? "",canvas.note);fflush(stdout)
            wait{m.files.count==5}
            precondition(m.tab==3 && canvas.current?.state=="ready")
            try capture(Studio(m:m),"canvas-final",1530,950)
            let filmID=canvas.current?.text("filmId") ?? ""
            canvas.review()
            // ChannelModel selects the film first, then reads the clock off the main queue.
            wait{m.tab==2 && m.film?.id==filmID && m.shots.count==2}
            precondition(m.film?.editable==true && m.shots.count==2 && m.player != nil)
            try capture(Studio(m:m),"canvas-review",1340,850)
            print("PASS native graph, sequence_out, pending library, review action and two-shot clock")
        }

        print("PASS native interface")
    }
}
