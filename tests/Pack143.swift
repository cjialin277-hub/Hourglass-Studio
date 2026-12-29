import Foundation
import SwiftUI
import AppKit
import AVKit
import Security

@main @MainActor enum Pack143 {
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
        guard Bundle.main.bundleIdentifier=="studio.oryn.channel.preview.b145",
              root.path.hasPrefix("/private/tmp/") || root.path.hasPrefix("/private/var/folders/"),
              Package.resources.path==root.deletingLastPathComponent().appendingPathComponent("Oryn.app/Contents/Resources").path else{exit(64)}
        let m=ChannelModel(),r=m.recipes,c=m.canvas
        wait{m.ready}
        precondition(r.draft.engine=="local" && r.draft.tts=="local")
        let styleId="style_film_lab"
        let raw:JSON=["schemaVersion":2,"id":styleId,"name":"光学设计室","baseWorld":"apple_white_lab",
                      "palette":["base":"#F8FAFE","surfaceDark":"#161F31","ink":"#171B26","accent":"#3B55D7",
                                 "aux":"#DCF1FF","warn":"#C15D2A","mint":"#249B79"],
                      "videoPromptPrefix":"柔和白光照明","codeSceneHint":"蓝色矢量线条",
                      "director":["visualMetaphorStyle":"由结构进入细节，沿光路移动视角。"]]
        let pack=StyleCloneModel(theme:raw)
        pack.save(r,apply:false){}
        wait{!pack.working};precondition(pack.saved,pack.note)
        let prior=r.styleId
        precondition(prior != styleId)
        m.newPlan();m.loadManualPacks()
        wait{m.manualPacks.count==1}
        precondition(m.productionRecipe(planned:true)?["styleId"] as? String==prior)
        m.manualPackId=styleId
        let oneShot=m.productionRecipe(planned:true)!
        precondition(oneShot["styleId"] as? String==styleId && (oneShot["customTheme"] as? JSON)?["revision"] as? Int==1)
        precondition(m.productionRecipe(planned:false)?["styleId"] as? String==prior && r.styleId==prior)
        let ignored=["styleId","customTheme","world"]
        let before=try JSONSerialization.data(withJSONObject:r.recipe.filter{!ignored.contains($0.key)},options:.sortedKeys)
        let after=try JSONSerialization.data(withJSONObject:oneShot.filter{!ignored.contains($0.key)},options:.sortedKeys)
        precondition(before==after)
        m.newPlan();precondition(m.manualPackId.isEmpty)
        m.manualPackId="style_absent"
        precondition(m.productionRecipe(planned:true)==nil)
        m.manualPackId=styleId
        try capture(Studio(m:m),"manual-pack",1280,820)
        m.manualPackId=styleId
        m.navigate(3);precondition(m.manualPackId.isEmpty)
        precondition((oneShot["customTheme"] as? JSON)?["id"] as? String==styleId && r.styleId==prior)
        print("PASS one-shot pack snapshot, channel and authority isolation, missing pack, new draft and exit reset")
        c.attach(m)
        wait(20){!c.busy && !c.boardId.isEmpty && c.availablePacks.count==1}
        c.overridePack=styleId
        let chosen=c.renderRecipe(r)
        precondition(chosen?["styleId"] as? String==styleId && r.styleId==prior)
        c.add(.stage)
        let stage=c.selected
        let options=c.stageLayouts(c.current!,store:r)!
        precondition(options.contains("split_left") && !options.contains("media_overlay"))
        precondition(c.stageComponents(c.current!)==["concept_focus","layered_cutaway"])
        c.set("aspect","9:16",id:stage)
        precondition(!c.stageLayouts(c.current!,store:r)!.contains("split_left"))
        c.set("aspect","16:9",id:stage)
        c.overridePack=""
        precondition(c.stageLayouts(c.current!,store:r)==nil)
        c.overridePack=styleId
        c.set("line","光从空气进入水中，传播方向发生了变化。",id:stage)
        precondition(c.stageComponents(c.current!).contains("flow_journey"))
        c.set("layoutMode","top_bottom",id:stage)
        c.set("component","flow_journey",id:stage)
        c.run(stage)
        wait(120){!c.busy}
        precondition(c.current?.state=="ready",c.note)
        let meta=c.current?.data["renderedLook"] as? JSON
        precondition(meta?["styleId"] as? String==styleId && r.styleId==prior)
        precondition(c.current?.text("layoutMode")=="top_bottom" && c.current?.text("component")=="flow_journey")
        c.set("component","flow_journey",id:stage)
        precondition(!c.dirty && c.current?.state=="ready")
        print("PASS v2 stage layout/diagram, no media overlay or portrait split, legacy restore and no-op reselection")
        print("PASS selected canvas pack isolation + local_stage");fflush(stdout)
        try capture(Studio(m:m),"pack-on-canvas",1440,960)
        let collector=ExemplarModel()
        collector.begin(["boardId":c.boardId,"nodeId":stage,"channelId":r.channelId],preferred:styleId)
        wait{!collector.busy}
        collector.collect()
        wait{!collector.busy}
        precondition(collector.note.contains("已存入"),collector.note)
        c.add(.sequence)
        let seq=c.selected
        precondition(c.connect(stage,seq,.video))
        c.run(seq)
        wait(120){!c.busy}
        precondition(c.current?.state=="ready",c.note)
        let filmId=c.current!.text("filmId")
        wait{m.files.contains{$0.id==filmId}}
        c.review()
        wait{m.tab==2 && m.film?.id==filmId && m.shots.count==1}
        precondition(m.film?.editable==true && m.shots.first?["renderedStyleId"] as? String==styleId)
        precondition(m.shots.first?["layoutMode"] as? String=="top_bottom" && m.shots.first?["component"] as? String=="flow_journey")
        collector.begin(["id":filmId,"index":0,"channelId":r.channelId],preferred:styleId)
        wait{!collector.busy};collector.collect();wait{!collector.busy}
        precondition(!collector.note.contains("已存入") && !collector.note.isEmpty)
        let original=m.shots.first?["layoutMode"] as? String ?? ""
        guard let target=m.shotLayouts.first(where:{$0 != original && $0 != "media_overlay"}) else{fatalError("layout unavailable")}
        m.layoutChange=target
        try capture(Studio(m:m),"layout-edit",1300,820)
        m.redo(0)
        wait(90){!m.busy}
        precondition(m.message.isEmpty,m.message)
        wait{m.shots.first?["layoutMode"] as? String==target && m.layoutChange.isEmpty}
        m.approve(false)
        wait{m.film?.state=="approved" && !m.busy && m.shots.count==1}
        try capture(Studio(m:m),"approved-collection",1300,820)
        collector.begin(["id":filmId,"index":0,"channelId":r.channelId],preferred:styleId)
        wait{!collector.busy};collector.collect();wait{!collector.busy}
        precondition(collector.note.contains("已存入"),collector.note)
        print("PASS canvas and approved film collections, rejected unapproved, redo layout",target);fflush(stdout)
        let feedback=root.appendingPathComponent("Feedback")
        try FileManager.default.createDirectory(at:feedback,withIntermediateDirectories:true)
        let events=(1...3).map{index in
            "{\"filmId\":\""+String(repeating:String(index),count:32)+"\",\"styleId\":\"style_film_lab\",\"styleRevision\":1,\"beforeTrack\":\"card\",\"afterTrack\":\"code\",\"wasSubstituted\":false}"
        }.joined(separator:"\n")+"\n"
        let log=feedback.appendingPathComponent("edit_events.jsonl")
        let existing=try String(contentsOf:log)
        precondition(existing.contains(filmId))
        try (existing+events).write(to:log,atomically:true,encoding:.utf8)
        pack.libraryInfo(r)
        wait{!pack.working}
        precondition(pack.draftPack != nil && pack.hints.count==1 && !pack.editingRevision,pack.note)
        pack.field("accent","","palette").wrappedValue="#007462"
        pack.compare(r)
        precondition(!pack.working && pack.hasNewExemplars)
        pack.openDraft()
        precondition(pack.editingRevision && !pack.hasNewExemplars && pack.palette["accent"]=="#007462")
        try capture(StyleCloneSheet(store:r,model:pack,tab:2),"pack-draft",940,665)
        precondition(r.applyStyle(styleId))
        c.overridePack=""
        precondition(c.stageLayouts(c.nodes.first{$0.id==stage}!,store:r)==options)
        pack.compare(r)
        wait(300){!pack.working}
        guard let proof=pack.comparison else{fatalError(pack.note)}
        precondition(proof.pairs.count==3)
        let changed=StyleCloneModel(theme:pack.theme)
        changed.comparison=proof
        changed.field("name","").wrappedValue="新稿"
        precondition(changed.comparison==nil)
        try capture(PackTrialPane(trial:proof,close:{},publish:{}),"pack-comparison",900,550)
        pack.publish(proof,r)
        wait{!pack.working}
        precondition(r.customTheme?["revision"] as? Int==2 && pack.revisions==[1] && pack.draftPack==nil,pack.note)
        pack.publish(proof,r)
        precondition(!pack.working)
        pack.exportSkill(reveal:false)
        wait{!pack.working}
        let skill=try String(contentsOf:root.appendingPathComponent("Styles/"+styleId+"/SKILL.md"))
        precondition(!skill.contains(root.path) && !skill.contains(filmId))
        pack.restore(PackRollback(styleId:styleId,revision:1),r)
        wait{!pack.working}
        precondition(pack.theme["revision"] as? Int==3 && r.customTheme?["revision"] as? Int==3,pack.note)
        precondition(pack.palette["accent"]?.uppercased()=="#3B55D7" && r.styleId==styleId)
        precondition(m.files.count==1 && m.files[0].state=="approved")
        print("PASS three-film hint, live three-pair comparison, revision change, stale-ticket refusal, export and rollback")
    }
}
