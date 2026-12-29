import Foundation
import Security
import AppKit

#if KEYCHAIN_TEST
/// No connection to CLI tools or third-party accounts. The keychain and model catalog are disposable.
@main @MainActor enum Models141 {
    static func main() throws {
        let root=Package.home,fm=FileManager.default
        guard Package.env["ORYN_ISOLATED_PATH"]=="1",Package.env["ORYN_WORKSPACE"]==root.path,
              root.path.hasPrefix("/private/tmp/"),root.lastPathComponent=="root",
              (try fm.contentsOfDirectory(atPath:root.path)).isEmpty else{exit(64)}
        NSApplication.shared.setActivationPolicy(.accessory)
        let url=root.deletingLastPathComponent().appendingPathComponent(UUID().uuidString+".keychain")
        var chain:SecKeychain?
        let password=UUID().uuidString
        guard SecKeychainCreate(url.path,UInt32(password.utf8.count),password,false,nil,&chain)==errSecSuccess,let chain else{exit(2)}
        Direct.Vault.fixture=Direct.Vault(testService:"studio.oryn.fixture."+UUID().uuidString,chain:chain)
        defer{Portal.close();Direct.Vault.readProbe=nil;Direct.Vault.fixture=nil;SecKeychainDelete(chain)}

        let store=RecipeStore(root:root),form=ConnectionForm(),vault=Direct.Vault()
        let a="https://api.siliconflow.cn/v1",b="https://api.example.com/v1"
        let ka=UUID().uuidString,kb=UUID().uuidString,ko=UUID().uuidString
        precondition(Direct.names==["OpenAI","OpenRouter","DeepSeek","Gemini","Custom"])
        store.draft.motionEngine="api"
        form.load(store);form.choice="Custom";form.customApiBase=" https://API.SILICONFLOW.cn:443/v1/ "
        form.secret=ka
        form.useKey(store,writing:false)
        precondition(form.configured && form.secret.isEmpty && form.note.contains("动效模型") && store.draft.service=="Custom" && store.draft.customApiBase==a)
        precondition(store.dirty && !store.persisted && (try? vault.read(a))==ka)
        form.load(store)
        precondition(form.choice=="Custom" && form.customApiBase==a && form.endpoint==a)
        store.draft.motionModel="motion-1"
        store.draft.videoModel="future-video/2026"
        store.draft.imageModel="future-image/2026"
        precondition(store.save())
        let first=RecipeStore(root:root)
        let motion=try Direct.prepared(first.recipe,includeWriting:false)
        precondition(first.draft.engine=="local" && motion["apiBase"] as? String==a && motion["_apiKey"] as? String==ka)
        precondition(first.draft.videoModel=="future-video/2026" && first.draft.imageModel=="future-image/2026")

        form.secret=ka;form.customApiBase=b
        precondition(!form.configured && form.secret.isEmpty && form.endpoint==b)
        form.useKey(store,writing:false)
        precondition(store.draft.customApiBase==a && !vault.contains(b))
        form.model="writer";form.secret=kb;form.useKey(store,writing:true)
        let second=RecipeStore(root:root)
        let writing=try Direct.prepared(second.recipe)
        precondition(second.draft.engine=="api" && second.draft.model=="writer")
        precondition(writing["apiBase"] as? String==b && writing["_apiKey"] as? String==kb)
        form.secret=kb;form.choice="OpenAI"
        precondition(form.secret.isEmpty && form.model.isEmpty && form.endpoint==Direct.urls[0])
        form.secret=ko;form.model="gpt-4.1";form.useKey(store,writing:true)
        precondition(store.draft.service=="OpenAI" && store.draft.customApiBase==nil)
        let open=try Direct.prepared(RecipeStore(root:root).recipe)
        precondition(open["apiBase"] as? String==Direct.urls[0] && open["_apiKey"] as? String==ko)
        form.choice="Custom";form.customApiBase=a;form.model="writer-2";form.useKey(store,writing:true)
        let again=try Direct.prepared(RecipeStore(root:root).recipe)
        precondition(again["apiBase"] as? String==a && again["_apiKey"] as? String==ka)
        try vault.remove(b)
        precondition(vault.contains(a) && vault.contains(Direct.urls[0]) && !vault.contains(b))
        var probes=0
        Direct.Vault.readProbe={_,_ in probes+=1;return errSecAuthFailed}
        for bad in [Direct.oauthService,Direct.creativeService,Direct.voiceService,Direct.tikhubService,
                    "https://api.openai.com.evil/v1","https://api.openai.com:1234/v1","https://user:pass@api.example.com",
                    "https://127.0.0.1","https://169.254.169.254","https://192.168.1.1","http://api.example.com/v1"]{
            precondition(Direct.address("Custom",custom:bad)==nil)
            precondition((try? Direct.prepared(["apiBase":bad,"engine":"api"]))==nil)
            form.customApiBase=bad;form.secret=kb;form.useKey(store,writing:false)
            precondition(store.draft.customApiBase==a && form.secret.isEmpty && !form.note.isEmpty)
        }
        precondition(probes==0)
        Direct.Vault.readProbe=nil
        let recipe=try Data(contentsOf:root.appendingPathComponent("ChannelRecipes.json"))
        for key in [ka,kb,ko]{precondition(recipe.range(of:Data(key.utf8))==nil)}
        print("PASS Models141 custom service, pending motion ID, normalized save/reopen, A → B → OpenAI → A, remove isolation, invalid endpoint rejection before access")

        let link=VidMuseConnection()
        let online:[JSON]=[
            ["name":"future-video","displayName":"未来视频","type":"video"],
            ["name":"future-image","displayName":"未来生图","type":"image"],
            ["name":"future-image","displayName":"重复","type":"image"],
            ["name":"invalid\nname","type":"video"],["type":"unknown","name":"unknown"]]
        let directory=root.appendingPathComponent("Catalogs")
        try fm.createDirectory(at:directory,withIntermediateDirectories:true)
        try JSONSerialization.data(withJSONObject:online).write(to:directory.appendingPathComponent("vidmuse-models.json"))
        link.load()
        precondition(link.videos==[VidMuseItem("future-video","未来视频")])
        precondition(link.images==[VidMuseItem("future-image","未来生图")])
        precondition(VidMuseItem.videos.count==11 && VidMuseItem.images.count==9)
        precondition(VidMuseItem.videos.contains{$0.id=="magi-2"} && VidMuseItem.images.contains{$0.id=="nano-banana-3/text-to-image"})
        let result:JSON=["value":["message":"已登录 · 可用积分 7","state":"ready","models":[["name":"new","type":"video"]]]]
        link.accept(result,action:"vidmuseLogin")
        precondition(link.ready && link.status.contains("积分 7") && link.videos.first?.id=="new" && link.images.isEmpty)
        link.accept(["error":"目录暂不可用"],action:"vidmuseCatalog")
        precondition(link.ready && link.videos.first?.id=="new" && link.note.contains("目录"))
        link.accept(["error":"超时"],action:"vidmuseStatus")
        precondition(!link.ready && link.note=="超时")
        for engine in RecipeStore.engines where engine != "local"{
            precondition(!TextModelChoices.suggestions(engine:engine,service:"Custom").isEmpty)
        }
        print("PASS Models141 catalog filtering, 11 video/9 image presets, custom IDs, status, refresh failure fallback, all CLI/API menus")
    }
}
#endif
