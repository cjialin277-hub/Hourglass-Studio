import Foundation
import Security
import AppKit
import SwiftUI

#if KEYCHAIN_TEST
@main @MainActor enum Round2 {
    static func main() throws {
        signal(SIGPIPE,SIG_IGN)
        guard Package.env["ORYN_ISOLATED_PATH"]=="1",
              Package.env["ORYN_WORKSPACE"]==Package.home.path,
              !FileManager.default.fileExists(atPath:Package.home.appendingPathComponent("Topics.txt").path)
              else {exit(64)}
        let root=Package.home
        let chainURL=root.deletingLastPathComponent().appendingPathComponent(UUID().uuidString+".keychain")
        var keychain:SecKeychain?
        let pass=UUID().uuidString
        let rc=SecKeychainCreate(chainURL.path,UInt32(pass.utf8.count),pass,false,nil,&keychain)
        guard rc==errSecSuccess,let chain=keychain else{print("temporary keychain failed",rc);exit(2)}
        let vault=Direct.Vault(testService:"studio.oryn.round2."+UUID().uuidString,chain:chain)
        Direct.Vault.fixture=vault
        defer{Portal.close();Direct.Vault.fixture=nil;SecKeychainDelete(chain)}
        let key="fixture-"+UUID().uuidString
        NSApplication.shared.setActivationPolicy(.accessory)
        let model=ChannelModel()
        let store=model.recipes
        store.draft.motionEngine="api"
        let fixture=root.appendingPathComponent("sample.json")
        let item=["title":"芯片为什么发热","description":"第一段讲晶体管开关。\r\n第二段讲电容充放电。\r\n第三段讲散热片面积。"]
        try JSONSerialization.data(withJSONObject:[item]).write(to:fixture)
        model.importSource(fixture)
        let first=model.pool
        precondition(model.message.isEmpty)
        #if BASELINE137
        do{try Direct.configure(store,service:"OpenRouter",key:key,writingModel:nil)}
        catch{print("137 configure",error.localizedDescription)}
        store.draft.motionModel="motion-fixture"
        print("137 BUG-137-01 service",store.draft.service ?? "nil","validation",store.validation ?? "nil")
        print("137 BUG-137-02 pool.count",first.count)
        precondition(store.draft.service==nil && store.validation != nil && first.count==3)
        print("REPRODUCED 2/2")
        #else
        try verify(store,model,key,vault,first)
        #endif
    }
}
#endif

#if KEYCHAIN_TEST && !BASELINE137
extension Round2 {
    // A fresh SwiftUI view exercises onAppear independently of the object assertions.
    static func capture<Content:View>(_ pane:Content,_ name:String,_ width:Int,_ height:Int) throws{
        let view=NSHostingView(rootView:pane.background(Color.white).environment(\.colorScheme,.light))
        view.sizingOptions=[]
        view.frame=NSRect(x:0,y:0,width:width,height:height)
        let panel=NSWindow(contentRect:view.frame,styleMask:[.borderless],backing:.buffered,defer:false)
        panel.contentView=view;panel.orderFront(nil)
        defer{panel.orderOut(nil)}
        RunLoop.current.run(until:Date().addingTimeInterval(0.25))
        view.layoutSubtreeIfNeeded()
        guard let rep=view.bitmapImageRepForCachingDisplay(in:view.bounds) else{throw CocoaError(.fileWriteUnknown)}
        view.cacheDisplay(in:view.bounds,to:rep)
        guard let png=rep.representation(using:.png,properties:[:]) else{throw CocoaError(.fileWriteUnknown)}
        try png.write(to:Package.home.appendingPathComponent(name+".png"))
    }
    static func verify(_ store:RecipeStore,_ m:ChannelModel,_ key:String,_ vault:Direct.Vault,_ first:[JSON]) throws{
        let root=Package.home
        let file=root.appendingPathComponent("ChannelRecipes.json")
        let fm=FileManager.default
        // Drive the same load and save actions as the settings popover.
        let form=ConnectionForm()
        form.load(store);form.choice="OpenRouter";form.secret=key
        form.useKey(store,writing:false)
        precondition(form.secret.isEmpty && form.note.contains("保存配方") && form.note.contains("动效模型"))
        precondition(store.draft.service=="OpenRouter" && store.draft.engine=="local")
        precondition(!fm.fileExists(atPath:file.path) && store.dirty && !store.persisted && !store.save())
        try capture(SettingsPane(m:m),"reopen",458,560)
        try capture(RecipePanel(store:store,onVoiceChange:{}),"pending",430,820)
        let reopened=ConnectionForm()
        reopened.load(store)
        precondition(reopened.choice=="OpenRouter" && reopened.secret.isEmpty)
        reopened.useKey(store,writing:false)
        precondition(reopened.note.contains("保存配方") && store.draft.service=="OpenRouter")
        store.draft.motionModel="motion-fixture"
        try capture(RecipePanel(store:store,onVoiceChange:{}),"ready",430,820)
        precondition(store.validation==nil && store.save())
        let loaded=RecipeStore(root:root)
        precondition(loaded.persisted && loaded.draft.service=="OpenRouter" && loaded.draft.motionModel=="motion-fixture")
        try capture(DirectPane(store:loaded).padding(22),"reload",458,316)
        let run=try Direct.prepared(loaded.recipe,includeWriting:false)
        precondition(run["apiBase"] as? String==Direct.urls[1] && run["_apiKey"] as? String==key)
        print("PASS 137-01 OpenRouter motion ID pending -> reopen -> blank key reuse -> complete, save, reload, prepare")
        print("UI",form.note)
        let initial=try Data(contentsOf:file)
        // A previous valid recipe must not be overwritten by a partial edit.
        loaded.draft.engine="api";loaded.draft.model=""
        form.load(loaded);form.choice="DeepSeek";form.secret=key
        form.useKey(loaded,writing:false)
        precondition(loaded.draft.service=="DeepSeek" && loaded.validation?.contains("写稿模型")==true)
        precondition((try? Data(contentsOf:file))==initial && RecipeStore(root:root).draft.service=="OpenRouter")
        loaded.draft.model="new-writer"
        precondition(loaded.validation==nil && loaded.save())
        let writing=RecipeStore(root:root)
        precondition(writing.draft.service=="DeepSeek" && writing.draft.model=="new-writer")
        print("PASS 137-01 writer model pending, prior on-disk recipe unchanged until final save")
        let prior=writing.draft
        form.load(writing);form.choice="Gemini";form.secret=""
        form.useKey(writing,writing:false)
        precondition(!vault.contains(Direct.urls[3]) && writing.draft==prior && !form.note.isEmpty)
        form.secret="bad key";form.useKey(writing,writing:false)
        precondition(writing.draft==prior && form.secret.isEmpty && !vault.contains(Direct.urls[3]))
        print("PASS 137-01 missing or rejected credential leaves draft unchanged")
        writing.draft.engine="opencode";writing.draft.model="cli-model";writing.seconds=""
        form.secret=key;form.useKey(writing,writing:false)
        precondition(writing.draft.service=="Gemini" && writing.draft.engine=="opencode" && writing.draft.model=="cli-model")
        precondition(form.note.contains("参考时长") && form.note.contains("保存配方"))
        writing.seconds="120";precondition(writing.save())
        writing.draft.tts="eleven";writing.draft.elevenVoice=""
        form.load(writing);form.choice="OpenRouter";form.model="  api-writer  "
        form.useKey(writing,writing:true)
        precondition(form.note.contains("声线") && writing.draft.service=="OpenRouter" && writing.draft.engine=="api")
        precondition(writing.draft.model=="api-writer" && RecipeStore(root:root).draft.engine=="opencode")
        writing.draft.elevenVoice="offline-id"
        precondition(writing.validation==nil && writing.save() && RecipeStore(root:root).draft==writing.draft)
        print("PASS 137-01 CLI writer preserved, seconds pending, explicit API writer with voice pending")
        let config=try Data(contentsOf:file)
        precondition(!String(decoding:config,as:UTF8.self).contains(key))
        let corrupt=root.appendingPathComponent("broken")
        try fm.createDirectory(at:corrupt,withIntermediateDirectories:true)
        let path=corrupt.appendingPathComponent("ChannelRecipes.json")
        let invalid=Data("{".utf8);try invalid.write(to:path)
        let locked=RecipeStore(root:corrupt)
        let original=locked.draft
        precondition((try? Direct.configure(locked,service:"OpenAI",key:key,writingModel:nil))==nil)
        precondition(locked.draft==original && !vault.contains(Direct.urls[0]) && (try? Data(contentsOf:path))==invalid)
        let io=RecipeStore(root:file)
        io.draft.engine="opencode";io.draft.model="retained"
        let snapshot=io.draft
        precondition((try? Direct.configure(io,service:"OpenRouter",key:"",writingModel:"api-model"))==nil)
        precondition(io.draft==snapshot && !io.warning.isEmpty && (try? Data(contentsOf:file))==config)
        print("PASS 137-01 protected corrupt file and real write failure preserve original data and draft, no plaintext in recipe")
        let body="第一段讲晶体管开关。 第二段讲电容充放电。 第三段讲散热片面积。"
        precondition(first.count==1 && first[0]["title"] as? String=="芯片为什么发热" && first[0]["summary"] as? String==body)
        print("PASS 137-02 CRLF item pool.count",first.count,"summary",body)
        try JSONSerialization.data(withJSONObject:first,options:[.prettyPrinted,.sortedKeys]).write(to:root.appendingPathComponent("pool.json"))
        let json=root.appendingPathComponent("roundtrip.JSON")
        func check(_ obj:Any,_ expected:[[String:String]]) throws{
            try JSONSerialization.data(withJSONObject:obj).write(to:json)
            m.importSource(json)
            precondition(m.message.isEmpty && (m.pool as? [[String:String]])==expected)
            let text=try String(contentsOf:m.topicURL,encoding:.utf8)
            precondition(text==m.topics && text.components(separatedBy:.newlines).count==expected.count)
        }
        let separators=["\r\n","\r","\n","\u{000B}","\u{000C}","\u{0085}","\u{2028}","\u{2029}"]
        for sep in separators {
            for field in ["description","spokenText","summary"]{
                let row=["title":" 甲"+sep+"  乙 ",field:"一"+sep+sep+"二"+sep+" 三 | 四"]
                try check([row],[["title":"甲 乙","summary":"一 二 三 | 四"]])
            }
        }
        print("PASS 137-02 8 line-break forms x 3 body fields, title and body folded separately")
        try check(["items":[["title":"\r\n","description":"第一段\r\n第二段\u{2028}第三段\u{2029}末段"]]],
                  [["title":"","summary":"第一段 第二段 第三段 末段"]])
        precondition(m.pool.count==1)
        let mixed=[["title":"A\r\nB","description":"one\r\ntwo\u{2028}three"],["title":"\n","summary":"\r"],["title":"only title"]]
        let expected=[["title":"A B","summary":"one two three"],["title":"only title","summary":""]]
        try check(["items":mixed],expected)
        let reload=ChannelModel()
        precondition((reload.pool as? [[String:String]])==expected)
        print("PASS 137-02 items wrapper, CRLF + U+2028 + U+2029, empty row dropped, order and reload verified")
        let extra=[
            ["title":"光纤怎样导光","description":"光沿纤芯传播。\r\n包层帮助约束光线。"],
            ["title":"电池怎样储能","spokenText":"充电时\u{2028}电能变为化学能。"],
            ["title":"风扇怎样散热","summary":"空气流动\u{2029}带走热量。"],
            ["title":"本批不应启动的第五题","description":"保留到下一次。"]
        ]
        let objects=[["title":"芯片为什么发热","description":"第一段讲晶体管开关。\r\n第二段讲电容充放电。\u{2028}第三段讲散热片面积。"]]+extra
        try check(["items":objects],[
            ["title":"芯片为什么发热","summary":body],
            ["title":"光纤怎样导光","summary":"光沿纤芯传播。 包层帮助约束光线。"],
            ["title":"电池怎样储能","summary":"充电时 电能变为化学能。"],
            ["title":"风扇怎样散热","summary":"空气流动 带走热量。"],
            ["title":"本批不应启动的第五题","summary":"保留到下一次。"]
        ])
        try JSONSerialization.data(withJSONObject:m.pool,options:[.prettyPrinted,.sortedKeys]).write(to:root.appendingPathComponent("five.json"))
        print("PASS 137-02 mixed five-object document produced exactly five pool entries")
        let plain=root.appendingPathComponent("topics.txt")
        try "第一题 | A\r\n第二题 | B\u{2028}第三题 | C".write(to:plain,atomically:true,encoding:.utf8)
        m.importSource(plain)
        precondition(m.pool.count==3 && m.message.isEmpty)
        let previous=m.topics
        try invalid.write(to:json);m.importSource(json)
        precondition(!m.message.isEmpty && m.topics==previous && (try? String(contentsOf:m.topicURL,encoding:.utf8))==previous)
        print("PASS 137-02 plain text stays line based, invalid JSON preserves current pool and disk")
        print("PASS 2/2")
    }
}
#endif
