import AppKit
import AVKit
import Security
import SwiftUI

#if KEYCHAIN_TEST
/// Native views, real copied G2 board and films. OAuth records and voice catalog are synthetic.
@main @MainActor enum Native141 {
    static let output=URL(fileURLWithPath:Package.env["ORYN_IMAGES"]!)
    static func spin(_ t:Double) {
        RunLoop.current.run(until:Date().addingTimeInterval(t))
    }
    static func wait(_ condition:()->Bool) {
        let deadline=Date().addingTimeInterval(20)
        while !condition(), Date()<deadline {spin(0.05)}
        precondition(condition(),"Native fixture did not settle")
    }
    static func descendants(_ view:NSView)->[NSView] {
        [view]+view.subviews.flatMap{descendants($0)}
    }
    static func save(_ view:NSView,_ name:String) throws {
        view.layoutSubtreeIfNeeded()
        let bounds=view.bounds
        let rep=NSBitmapImageRep(bitmapDataPlanes:nil,pixelsWide:Int(ceil(bounds.width*2)),
            pixelsHigh:Int(ceil(bounds.height*2)),bitsPerSample:8,samplesPerPixel:4,
            hasAlpha:true,isPlanar:false,colorSpaceName:.deviceRGB,bytesPerRow:0,bitsPerPixel:0)!
        rep.size=bounds.size
        view.cacheDisplay(in:bounds,to:rep)
        if name=="settings",let context=NSGraphicsContext(bitmapImageRep:rep) {
            // A scroll document is transparent. Use its actual window backing behind the content.
            NSGraphicsContext.saveGraphicsState()
            NSGraphicsContext.current=context
            NSColor(fog).setFill()
            NSRect(origin:.zero,size:bounds.size).fill(using:.destinationOver)
            NSGraphicsContext.restoreGraphicsState()
        }
        let data=rep.representation(using:.png,properties:[:])!
        try data.write(to:output.appendingPathComponent(name+".png"))
        print("PNG",name,rep.pixelsWide,rep.pixelsHigh,data.count);fflush(stdout)
        precondition(data.count>8000,"Empty capture")
    }
    static func capture<Content:View>(_ content:Content,_ name:String,_ width:Int,_ height:Int,
                                     scroll:Bool=false,settings:Bool=false,prepare:()->Void={}) throws {
        let view=NSHostingView(rootView:content.background(Color.white).environment(\.colorScheme,.light))
        view.sizingOptions=[]
        view.frame=NSRect(x:0,y:0,width:width,height:height)
        let panel=NSWindow(contentRect:view.frame,styleMask:[.borderless],backing:.buffered,defer:false)
        panel.contentView=view
        panel.orderFront(nil)
        defer{panel.orderOut(nil)}
        spin(0.45)
        prepare()
        spin(0.4)
        view.layoutSubtreeIfNeeded()
        if scroll || settings {
            let targets=descendants(view).compactMap{$0 as? NSScrollView}.filter {
                ($0.documentView?.bounds.height ?? 0) > $0.contentSize.height+5
            }
            for target in targets {
                print("Scroll",name,target.frame,target.documentView!.bounds)
            }
            if let scroller=targets.max(by:{$0.contentSize.height<$1.contentSize.height}),
               let doc=scroller.documentView {
                if name=="recipe" {
                    precondition(scroller.contentSize.width<=CGFloat(width)-12,"Recipe extends outside the pane")
                }
                func move(_ y:CGFloat) {
                    scroller.contentView.scroll(to:NSPoint(x:0,y:y))
                    scroller.reflectScrolledClipView(scroller.contentView)
                    spin(0.4)
                }
                if settings {
                    try save(view,"settings-top")
                    move((doc.bounds.height-scroller.contentSize.height)/2)
                    try save(view,"settings-middle")
                    move(doc.bounds.height-scroller.contentSize.height)
                    try save(view,"settings-bottom")
                    move(0)
                    try save(doc,name)
                    return
                }
                move(doc.bounds.height-scroller.contentSize.height)
            }
            precondition(!settings,"Missing the settings scroll document")
        }
        try save(view,name)
    }

    static func main() throws {
        signal(SIGPIPE,SIG_IGN)
        let root=Package.home
        guard Package.env["ORYN_ISOLATED_PATH"]=="1",Package.env["ORYN_WORKSPACE"]==root.path,
              root.path.hasPrefix("/private/tmp/"),root.lastPathComponent=="root",
              root.deletingLastPathComponent().path==output.deletingLastPathComponent().path,
              !root.path.lowercased().contains("hourglass studio"),
              WorkspacePath.resolved(root).path==root.path,
              WorkspacePath.resolved(output).path==output.path else{print("Invalid isolated paths",root.path,output.path);exit(64)}
        NSApplication.shared.setActivationPolicy(.accessory)
        let url=root.deletingLastPathComponent().appendingPathComponent(UUID().uuidString+".keychain")
        var chain:SecKeychain?
        let password=UUID().uuidString
        guard SecKeychainCreate(url.path,UInt32(password.utf8.count),password,false,nil,&chain)==errSecSuccess,let chain else{exit(2)}
        Direct.Vault.fixture=Direct.Vault(testService:"studio.oryn.fixture."+UUID().uuidString,chain:chain)
        defer{Portal.close();Direct.Vault.fixture=nil;SecKeychainDelete(chain)}
        let model=ChannelModel(),recipe=model.recipes,canvas=model.canvas
        wait{model.ready && !model.files.isEmpty}
        precondition(!model.busy && !model.automating)
        let boardID="board_avatar141"
        let assets=root.appendingPathComponent("Canvas/"+boardID+"/assets")
        let portrait=try FileManager.default.contentsOfDirectory(at:assets,includingPropertiesForKeys:nil)
            .first{$0.lastPathComponent.hasPrefix("presenter-") && $0.pathExtension=="jpg"}!
        let token:JSON=["access":UUID().uuidString,"refresh":UUID().uuidString,"expiry":Date().timeIntervalSince1970+3600]
        try Direct.storeOAuth(token)
        let dir=root.appendingPathComponent("Catalogs")
        try FileManager.default.createDirectory(at:dir,withIntermediateDirectories:true)
        let account:JSON=["connected":true,"tier":"本地模拟","used":250,"limit":2000,
                          "checkedAt":Int(Date().timeIntervalSince1970),"avatarModels":["heygen-avatar6-turbo"]]
        let voices:[JSON]=[["id":"TestVoice_019","name":"星遥 · 普通话","category":"generated"]]
        for (name,data) in [("account",account as Any),("voices",voices as Any)] {
            try JSONSerialization.data(withJSONObject:data).write(to:dir.appendingPathComponent("elevenlabs-"+name+".json"),options:.atomic)
        }
        let link=ElevenConnection.shared
        link.reload()
        precondition(link.linked && link.voices.count==1)
        recipe.channel="光学实验室"
        recipe.draft.tts="eleven";recipe.draft.elevenVoice="TestVoice_019";recipe.draft.elevenModel="eleven_v4"
        recipe.draft.presenter=portrait.path;recipe.draft.avatarModel="heygen-avatar6-turbo"
        recipe.draft.service="OpenAI";recipe.draft.engine="api";recipe.draft.model="gpt-4.1"
        recipe.draft.motionEngine="gemini";recipe.draft.motionModel="gemini-2.5-flash"
        recipe.draft.videoModel="seedance-2.6";recipe.draft.imageModel="nano-banana-3/text-to-image"
        precondition(recipe.save(),recipe.validation ?? "failed to persist recipe")
        model.checkReady()
        wait{model.ready && !model.monitor.working}
        model.topics="光的旅程 | 棱镜怎样分解白光？\n海水为什么是蓝色的？\n光纤怎样传递信号？\n彩虹如何形成？"
        print("Isolated native views · synthetic ElevenLabs metadata · no external provider calls")
        try capture(SettingsPane(m:model),"settings",572,640,settings:true)
        try capture(SettingsPane(m:model,focus:"eleven"),"settings-eleven",572,640)
        try capture(SettingsPane(m:model,focus:"vidmuse"),"settings-vidmuse",572,640)
        recipe.draft.service="Custom"
        recipe.draft.customApiBase="https://api.siliconflow.cn/v1"
        try capture(SettingsPane(m:model),"settings-custom",572,640)
        recipe.draft.service="OpenAI"
        recipe.draft.customApiBase=nil
        model.navigate(0)
        wait{model.tab==0}
        try capture(RecipePanel(store:recipe,onVoiceChange:model.checkReady),"recipe",415,727,scroll:true)
        try capture(Studio(m:model),"channel",1430,1150,scroll:true)
        model.navigate(3)
        canvas.attach(model)
        wait{!canvas.busy && canvas.boardId==boardID && !canvas.nodes.isEmpty}
        precondition(canvas.nodes.count==8 && canvas.edges.count==9)
        precondition(Set(canvas.nodes.map{$0.kind.rawValue})==Set(CanvasKind.allCases.map{$0.rawValue}))
        for node in canvas.nodes {
            precondition(node.state=="ready" && canvas.edges.contains{$0.from==node.id || $0.to==node.id})
            if node.kind != .script {precondition(canvas.thumb(node) != nil)}
        }
        canvas.pick("host")
        try capture(Studio(m:model),"canvas",1650,1100,prepare:{
            canvas.fit()
            canvas.flush()
            wait{!canvas.saving && !canvas.busy}
        })
        canvas.pick("scene")
        try capture(Studio(m:model),"canvas-video",1650,1100)
        canvas.pick("final")
        try capture(Studio(m:model),"canvas-final",1650,1100)
        let final=canvas.current!
        let id=final.text("filmId")
        guard final.kind == .sequence,let row=model.files.first(where:{$0.id==id}),
              let local=LocalMedia.file(row.path) else{exit(3)}
        canvas.preview(final)
        wait{canvas.viewing && canvas.movie != nil}
        let player=canvas.movie!
        player.isMuted=true
        wait{player.currentItem?.status == .readyToPlay}
        precondition((player.currentItem?.asset as? AVURLAsset)?.url.path==local.path)
        player.play()
        wait{player.currentTime().seconds>0.1}
        player.pause()
        canvas.viewing=false
        print("PASS G2 board",boardID,"8 cards / 7 kinds / 9 connected wires, final preview",id,player.currentTime().seconds)
        precondition(!model.busy && !model.automating)
    }
}
#endif
