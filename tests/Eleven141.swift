import Foundation
import AppKit
import Security

#if KEYCHAIN_TEST
/// Local-only host. No network, external login or default keychain access.
@main @MainActor enum Eleven141 {
    static func main() throws {
        let root=Package.home
        guard Package.env["ORYN_ISOLATED_PATH"]=="1",Package.env["ORYN_WORKSPACE"]==root.path,
              root.path.hasPrefix("/private/tmp/"),root.lastPathComponent=="root",
              (try FileManager.default.contentsOfDirectory(atPath:root.path)).isEmpty else{exit(64)}
        NSApplication.shared.setActivationPolicy(.accessory)
        let url=root.deletingLastPathComponent().appendingPathComponent(UUID().uuidString+".keychain")
        var chain:SecKeychain?
        let password=UUID().uuidString
        guard SecKeychainCreate(url.path,UInt32(password.utf8.count),password,false,nil,&chain)==errSecSuccess,let chain else{exit(2)}
        Direct.Vault.fixture=Direct.Vault(testService:"studio.oryn.fixture."+UUID().uuidString,chain:chain)
        defer{Portal.close();Direct.Vault.readProbe=nil;Direct.Vault.fixture=nil;SecKeychainDelete(chain)}
        let vault=Direct.Vault(),link=ElevenConnection.shared
        let access=UUID().uuidString,refresh=UUID().uuidString,replacement=UUID().uuidString
        let xi=UUID().uuidString,creative=UUID().uuidString,apiA=UUID().uuidString,apiB=UUID().uuidString
        let options:JSON=["tts":"eleven","presenter":"portrait.jpg","_apiKey":"untrusted"]
        let token:JSON=["access":access,"refresh":refresh,"expiry":Date().timeIntervalSince1970+3600,"unsafe":"omit"]
        precondition(!Direct.hasElevenCredential())
        precondition((try? Direct.prepared(options,voice:true))==nil)
        try link.accept(["_elevenOAuth":token,"account":["tier":"test","used":1,"limit":10],
                         "voices":[["id":"sample_1","name":"中文示例","category":"demo"]]],login:true)
        precondition(link.linked && link.status.contains("1 / 10") && link.voices.first?["id"] as? String=="sample_1")
        precondition(Direct.hasElevenCredential())
        var calls=[(String,Bool)]()
        Direct.Vault.readProbe={base,interactive in calls.append((base,interactive));return nil}
        precondition(link.renewable==true && link.renewalNote.contains("自动续期"))
        let reopened=ElevenConnection()
        reopened.reload()
        precondition(reopened.linked && reopened.renewable==nil && reopened.renewalNote.contains("待确认"))
        precondition(calls.isEmpty)
        let current=try Direct.prepared(options,voice:true,avatar:true)
        let credential=current["_elevenOAuth"] as? JSON
        precondition(current["_apiKey"]==nil && current["voiceModel"] as? String=="eleven_v4")
        precondition(credential?["access"] as? String==access && credential?["refresh"] as? String==refresh && credential?["unsafe"]==nil)
        precondition(calls.count==3 && calls.allSatisfy{$0.1})
        calls=[]
        _=try Direct.prepared(options,voice:true,interactive:false)
        precondition(calls.count==3 && calls.allSatisfy{!$0.1})
        calls=[]
        let local=try Direct.prepared(["tts":"local","_elevenOAuth":token,"_elevenKey":xi,"_creativeToken":creative],voice:true)
        precondition(calls.isEmpty && local.keys.count==1)
        try link.accept(["_elevenOAuth":["access":access,"expiry":Date().timeIntervalSince1970+3600]],login:false)
        precondition(link.renewable==false && link.renewalNote.contains("重新登录") && calls.isEmpty)
        try link.accept(["_elevenOAuth":["access":replacement,"refresh":refresh,"expiry":Date().timeIntervalSince1970+3600],
                         "error":"声线列表暂不可用"],login:false)
        precondition(link.renewable==true && link.renewalNote.contains("自动续期") && calls.isEmpty)
        print("PASS renewal status unknown, absent, rotated, no silent secret reads")
        let fresh=try Direct.decodeOAuth(vault.read(Direct.oauthService))
        precondition(fresh["access"] as? String==replacement && link.note.contains("暂不可用"))
        precondition((try? Direct.storeOAuth(["access":"invalid\n","expiry":123]))==nil)
        precondition((try? Direct.storeOAuth(["access":access,"expiry":true]))==nil)
        let catalog=root.appendingPathComponent("Catalogs")
        try FileManager.default.createDirectory(at:catalog,withIntermediateDirectories:true)
        let old=catalog.appendingPathComponent("elevenlabs-voices.json")
        try JSONSerialization.data(withJSONObject:link.voices).write(to:old)
        link.reload()
        precondition(link.voices.count==1)
        try link.accept(["_elevenOAuth":token,"account":["tier":"changed"]],login:true)
        link.reload()
        precondition(link.voices.isEmpty && !FileManager.default.fileExists(atPath:old.path))
        let store=RecipeStore(root:root)
        store.draft.tts="eleven";store.draft.elevenVoice="test_voice_1"
        precondition(store.recipe["voiceModel"] as? String=="eleven_v4")
        for model in ["eleven_v4","eleven_v3","eleven_multilingual_v2","eleven_flash_v2_5","custom-model.1"] {
            store.draft.elevenModel=model
            precondition(store.save())
            precondition(RecipeStore(root:root).recipe["voiceModel"] as? String==model)
        }
        for model in ["bad/model",String(repeating:"x",count:81),"a\nb"] {
            store.draft.elevenModel=model
            precondition(store.validation != nil)
        }
        store.draft.elevenModel=nil
        try vault.store(xi,Direct.voiceService)
        try vault.store(creative,Direct.creativeService)
        let all=try Direct.prepared(options,voice:true,avatar:true)
        precondition(all["_elevenKey"] as? String==xi && all["_creativeToken"] as? String==creative && all["_elevenOAuth"] != nil)
        let host=CanvasNode(["id":"host","kind":"avatar","tts":"eleven"])!
        let picture=CanvasEdge(from:"portrait",to:"host",port:.image)
        let speech=CanvasEdge(from:"stage",to:"host",port:.audio)
        let localChannel:JSON=["tts":"local","engine":"api","motionEngine":"api"]
        calls=[]
        precondition((try? CanvasModel.withCredentials([host],edges:[],recipe:localChannel))==nil && calls.isEmpty)
        let wired=try CanvasModel.withCredentials([host],edges:[picture,speech],recipe:localChannel)
        precondition(wired["_elevenOAuth"] != nil && wired["_elevenKey"]==nil && wired["_apiKey"]==nil)
        precondition(calls.count==2 && calls.allSatisfy{$0.1 && $0.0 != Direct.voiceService})
        calls=[]
        let own=try CanvasModel.withCredentials([host],edges:[picture],recipe:localChannel)
        precondition(own["_elevenKey"] != nil && own["tts"] as? String=="local" && calls.count==3)
        print("PASS wired avatar requests no TTS or writing key, own speech prepared once, missing presenter blocked")
        let initial=own["_elevenOAuth"] as! JSON
        let next:JSON=["access":UUID().uuidString,"refresh":UUID().uuidString,"expiry":2400000000]
        let switched:JSON=["access":UUID().uuidString,"refresh":UUID().uuidString,"expiry":2400001000]
        calls=[]
        var writes=[Bool]()
        Direct.Vault.rotationProbe={interactive in writes.append(interactive);return errSecInteractionNotAllowed}
        precondition((try? link.persistRenewal(next,replacing:initial))==nil)
        precondition(writes==[false] && link.note.contains("钥匙串"))
        Direct.Vault.rotationProbe={interactive in writes.append(interactive);return nil}
        try link.persistRenewal(next,replacing:initial)
        let adopted=try link.credentialForRenewal(initial)
        precondition(adopted["access"] as? String==next["access"] as? String)
        precondition((try? link.persistRenewal(switched,replacing:initial))==nil)
        try link.accept(["_elevenOAuth":switched],login:true)
        precondition((try? link.credentialForRenewal(initial))==nil)
        precondition((try? link.persistRenewal(initial,replacing:next))==nil)
        let actual=try Direct.decodeOAuth(vault.read(Direct.oauthService,interactive:false))
        precondition(actual["access"] as? String==switched["access"] as? String)
        link.remove()
        precondition((try? link.persistRenewal(next,replacing:switched))==nil)
        precondition(writes==[false,false] && calls.allSatisfy{!$0.1})
        Direct.Vault.rotationProbe=nil
        print("PASS silent denial, parallel successor adoption, no stale writes on account switch, logout or late callback")
        precondition(link.renewable==nil && !link.renewalNote.contains("自动续期"))
        precondition(!link.linked && !vault.contains(Direct.oauthService) && store.recipe["voiceModel"] as? String=="eleven_multilingual_v2")
        let avatar=try Direct.prepared([:],avatar:true,hasAvatarImage:true)
        precondition(avatar["_elevenKey"]==nil && avatar["_creativeToken"] as? String==creative)
        try vault.remove(Direct.voiceService)
        let creativeOnly=try Direct.prepared(options,voice:true)
        precondition(creativeOnly["_creativeToken"] as? String==creative && Direct.hasElevenCredential())
        try vault.remove(Direct.creativeService)
        try vault.store(xi,Direct.voiceService)
        let xiOnly=try Direct.prepared(options,voice:true)
        precondition(xiOnly["_elevenKey"] as? String==xi && Direct.hasElevenCredential())
        precondition((try? Direct.prepared(options,avatar:true))==nil)
        try link.accept(["account":["tier":"starter","used":1,"limit":7]],login:false)
        precondition(!link.linked && link.status.contains("1 / 7"))
        link.manualChanged()
        precondition(link.account.isEmpty)
        let endpointA="https://api.example.com/v1",endpointB="https://api.example.com/v2"
        precondition(Direct.validatedCustomAddress("  https://API.example.com:443/v1/ ")==endpointA)
        for bad in [Direct.creativeService,Direct.oauthService,Direct.voiceService,Direct.tikhubService]+Direct.urls+[
            "http://api.example.com/v1","https://api.example.com/../v1","https://api.example.com?a=b","https://api.example.com/#x",
            "https://user:pass@api.example.com","https://api.example.com:0/v1","https://api.example.com:65536/v1",
            "https://127.0.0.1","https://127.1","https://0177.0.0.1","https://2130706433","https://0x7f000001",
            "https://localhost","https://localhost.local","https://metadata.google.internal","https://169.254.169.254",
            "https://10.0.0.1","https://100.64.1.2","https://172.16.3.4","https://192.168.0.1","https://198.18.0.1",
            "https://[::1]","https://[::ffff:127.0.0.1]","https://[fe80::1]","https://[fc00::1]","https://[2001:db8::1]",
            "https://api.example.com/v1\n","https://api.example.com/"+String(repeating:"a",count:180)
        ] {precondition(Direct.validatedCustomAddress(bad)==nil,"invalid base accepted: "+bad)}
        try vault.store(apiA,endpointA)
        try vault.store(apiB,endpointB)
        precondition((try? vault.read(endpointA))==apiA && (try? vault.read(endpointB))==apiB)
        try vault.remove(endpointA)
        precondition(!vault.contains(endpointA) && (try? vault.read(endpointB))==apiB && (try? vault.read(Direct.voiceService))==xi)
        for case let file as URL in FileManager.default.enumerator(at:root,includingPropertiesForKeys:nil)! {
            if (try file.resourceValues(forKeys:[.isRegularFileKey])).isRegularFile==true {
                let data=try Data(contentsOf:file)
                for key in [access,refresh,replacement,xi,creative,apiA,apiB] {precondition(data.range(of:Data(key.utf8))==nil)}
            }
        }
        print("PASS Eleven141 isolated keychain, credential rotation, ACL, selection, models, custom URL isolation, no workspace secrets")
    }
}
#endif
