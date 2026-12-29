import Foundation
import AppKit
import SwiftUI

@main @MainActor enum Profile21 {
    static func capture<V:View>(_ content:V,_ name:String,width:Int,height:Int)throws {
        let folder=URL(fileURLWithPath:Package.env["ORYN_IMAGES"]!)
        let panel=NSWindow(contentRect:NSRect(x:0,y:0,width:width,height:height),styleMask:[.borderless],backing:.buffered,defer:false)
        let view=NSHostingView(rootView:content.background(Color.white).environment(\.colorScheme,.light))
        view.sizingOptions=[]
        view.frame=NSRect(x:0,y:0,width:width,height:height)
        panel.contentView=view;panel.orderFront(nil)
        defer{panel.orderOut(nil)}
        RunLoop.current.run(until:Date().addingTimeInterval(0.25))
        view.layoutSubtreeIfNeeded()
        let rep=view.bitmapImageRepForCachingDisplay(in:view.bounds)!
        view.cacheDisplay(in:view.bounds,to:rep)
        try rep.representation(using:.png,properties:[:])!.write(to:folder.appendingPathComponent(name+".png"))
    }
    static func main() throws {
        precondition(Package.env["ORYN_ISOLATED_PATH"]=="1" && Package.env["ORYN_WORKSPACE"]==Package.home.path)
        let root=Package.home.appendingPathComponent("profile-test")
        let fm=FileManager.default
        precondition(!fm.fileExists(atPath:root.path))
        try fm.createDirectory(at:root,withIntermediateDirectories:true)
        let url=root.appendingPathComponent("ChannelRecipes.json")
        let before=RecipeSettings()
        let settings=try JSONSerialization.jsonObject(with:JSONEncoder().encode(before))
        let old:JSON=["channel":"芯片观察","active":"brief","settings":settings,
                      "copies":["brief":["referenceSeconds":91,"outline":"抛出问题，最后给出建议。"]]]
        let legacy=try JSONSerialization.data(withJSONObject:old)
        try legacy.write(to:url)
        let store=RecipeStore(root:root)
        precondition(store.persisted && store.channelId=="ch_default" && store.channel=="芯片观察" && store.seconds=="91")
        precondition(store.templates.count==5 && store.selected=="brief" && (try? Data(contentsOf:url))==legacy)
        precondition(!store.deleteTemplate())
        precondition(store.createTemplate(clone:true))
        store.template.name="硬核拆账"
        store.template.persona="一线硬件工程师，语气冷静，直说成本。"
        store.template.rhythm="每镜一句，先抛结论再解释机制。"
        store.template.fixedOpening="先看一笔账。"
        store.template.fixedClosing="这才是实际成本。"
        store.template.forbiddenWords=["家人们","众所周知","划时代"]
        for (index,name) in ["钩子","机制","边界","判断"].enumerated() {
            store.template.blocks.append(CopyBlock(name:name,pattern:["从成本反差开场","拆解工作原理","给出一个反例","落到选型建议"][index],
                                                   mustHave:["具体金额","证据","使用条件","适用人群"][index],
                                                   preferredTrack:index==1 ? "code":"card",shots:[2,4,2,1][index]))
        }
        store.toggleLock()
        precondition(store.template.locked && store.save())
        let orig=store.template, body=try Data(contentsOf:url)
        let file=try JSONDecoder().decode(ProfileBook.self,from:body)
        precondition(file.schema==2 && file.channels[0].activeTemplateId==orig.id)
        precondition((store.recipe["copyTemplate"] as? JSON)?["fixedOpening"] as? String == orig.fixedOpening)
        precondition(store.recipe["copyId"] as? String==orig.id)
        precondition(store.recipe["channelId"] as? String==store.channelId)
        store.outline="不应保存"
        precondition(!store.save() && (try? Data(contentsOf:url))==body)
        store.template=orig
        precondition(!store.deleteTemplate())
        NSApplication.shared.setActivationPolicy(.accessory)
        try capture(TemplateSheet(store:store),"profile-locked",width:730,height:650)
        try capture(RecipePanel(store:store),"profile-panel",width:430,height:780)
        print("PASS schema 1 memory-only load, 5 seeds, custom fixed script, 4 blocks, lock prevents edits and deletion")
        let primary=store.channelId
        precondition(store.createChannel())
        let second=store.channelId
        precondition(store.templates.count==5 && second != primary)
        store.channel="材料实验室"
        precondition(store.createTemplate())
        store.template.name="三分钟实验"
        store.template.fixedOpening="实验开始。"
        store.template.fixedClosing="下次再测。"
        store.template.blocks=orig.blocks
        store.template.forbiddenWords=["实验"]
        precondition(!store.save())
        store.template.forbiddenWords=["家人们"]
        store.template.blocks[0].shots=240
        precondition(!store.save())
        store.template.blocks[0].shots=3
        store.toggleLock()
        precondition(store.save() && store.template.locked)
        let alternate=store.template
        store.channel="实验测试"
        store.requestChannel(primary)
        precondition(store.pending==primary && store.channelId==second)
        store.resolveSwitch(saveEdits:false)
        precondition(store.channelId==primary && store.template==orig && store.seconds=="91")
        precondition(store.createChannel(clone:true))
        let third=store.channelId
        precondition(third != primary && third != second && store.template==orig)
        store.toggleLock()
        store.template.fixedOpening="按新频道的要求讲。"
        precondition(store.save() && store.deleteTemplate() && store.templates.count==5)
        let loaded=RecipeStore(root:root)
        loaded.requestChannel(primary)
        precondition(loaded.template==orig)
        loaded.requestChannel(second)
        precondition(loaded.template==alternate && loaded.channel=="材料实验室")
        print("PASS independent profiles, clone, unlock, delete, dirty discard, persisted rules, forbidden fixed phrases and excessive shots rejected")
        let archive=root.appendingPathComponent("OrynArchive-132")
        try fm.createDirectory(at:archive,withIntermediateDirectories:false)
        var old1=old,old2=old
        old1["channel"]="导入一";old2["channel"]="导入二"
        old1["templates"]=[orig.snapshot]
        old1["activeTemplateId"]=orig.id
        let data=try JSONSerialization.data(withJSONObject:["archive1":old1,"archive2":old2])
        let catalog=archive.appendingPathComponent("ChannelRecipes-132.json")
        try data.write(to:catalog)
        precondition(loaded.importLegacy() && loaded.channels.count==5)
        precondition(loaded.importLegacy() && loaded.channels.count==5)
        loaded.requestChannel(loaded.channels[3].id)
        precondition(loaded.template==orig && loaded.channel=="导入一")
        let preserved=try Data(contentsOf:url)
        try Data("{".utf8).write(to:catalog)
        precondition(!loaded.importLegacy() && (try? Data(contentsOf:url))==preserved)
        print("PASS 132 catalog import old + enhanced, no duplicates, malformed import keeps current file")
    }
}
