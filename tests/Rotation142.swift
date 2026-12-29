import Foundation
import CryptoKit
import AppKit
import Security

#if KEYCHAIN_TEST
/// Run with tests/swift21.sh APP NEW_ABSOLUTE_TEMP_FOLDER Rotation142.
/// For the sealed 141 comparison compile the same test with -D BASELINE141 in a copy.
@main @MainActor enum Rotation142 {
    struct Failure: Error {let reason:String}
    static func check(_ condition:Bool,_ reason:String) throws{
        if !condition{throw Failure(reason:reason)}
    }
    static let root=Package.home
    static let home=root.deletingLastPathComponent().appendingPathComponent("home")
    static let issuer=home.appendingPathComponent("issuer.json")
    static let fm=FileManager.default
    static func digest(_ key:String)->String {
        SHA256.hash(data:Data(key.utf8)).map{String(format:"%02x",$0)}.joined()
    }
    static func state()throws->JSON{
        try JSONSerialization.jsonObject(with:Data(contentsOf:issuer)) as! JSON
    }
    static func current()throws->JSON{
        try Direct.decodeOAuth(Direct.Vault().read(Direct.oauthService,interactive:false))
    }
    // Advance only the expiry field of the saved pair. Never synthesize or repair the next token.
    static func expire()throws{
        var token=try current()
        token["expiry"]=Int(Date().timeIntervalSince1970)-30
        try Direct.storeOAuth(token)
    }
    static func call(_ query:JSON,connect:Bool=false)throws->JSON{
        var received:JSON?
        var prompted=false
        Direct.Vault.readProbe={_,interactive in if interactive {prompted=true};return nil}
        defer{Direct.Vault.readProbe=nil}
        if connect {Portal.connect(query){received=$0}}
        else{Portal.submit(query){received=$0}}
        let end=Date().addingTimeInterval(100)
        while received==nil && Date()<end {RunLoop.current.run(until:Date().addingTimeInterval(0.03))}
        guard let reply=received else{throw Failure(reason:"worker timeout")}
        try check(!prompted,"interactive keychain access while worker ran")
        let contents=try JSONSerialization.data(withJSONObject:reply)
        for field in ["_elevenOAuth","_renewOAuth","refresh_token","access_token"]{
            try check(contents.range(of:Data(field.utf8))==nil,"private credential field escaped to business callback")
        }
        replies.append(contents)
        return reply
    }
    static var replies=[Data]()
    static var secrets=[String]()
    static var silentWrites=0
    static var promptedWrite=false
    static func audit(_ step:Int,_ operation:String)throws{
        let token=try current(),log=try state()
        let pids=log["pids"] as! [Int]
        try check(pids.count==step && Set(pids).count==step && log["denied"] as? Int==0,"one grant per independent worker")
        for key in ["access","refresh"]{
            guard let value=token[key] as? String else{throw Failure(reason:"keychain token missing")}
            try check(!secrets.contains(value) && digest(value)==log[key+"Hash"] as? String,"keychain did not follow issuer")
            secrets.append(value)
        }
        try check((token["expiry"] as! NSNumber).doubleValue > Date().timeIntervalSince1970+120,"expiry not advanced")
        try check(silentWrites==step && !promptedWrite,"rotation must update the existing keychain without UI")
        let link=ElevenConnection.shared
        try check(link.linked && link.renewable==true,"Swift renewal state not propagated")
        print("PASS",step,operation,"worker",pids.last!,"one-use grant and silent keychain update")
        fflush(stdout)
    }
    static func checkRedaction()throws{
        let needles=secrets.map{Data($0.utf8)}
        func clean(_ data:Data)throws{
            try check(!needles.contains{data.range(of:$0) != nil},"credential escaped to disk or callback")
        }
        for reply in replies {try clean(reply)}
        try clean(Data(contentsOf:issuer))
        let files=fm.enumerator(at:root,includingPropertiesForKeys:[.isRegularFileKey])!
        var count=0
        for case let file as URL in files where try file.resourceValues(forKeys:[.isRegularFileKey]).isRegularFile==true {
            try clean(Data(contentsOf:file,options:.mappedIfSafe))
            count+=1
        }
        try check(count>0,"empty workspace")
        print("PASS scanned",count,"workspace files plus all business callbacks, zero plain credentials")
    }
    static func run() throws {
        signal(SIGPIPE,SIG_IGN)
        let resources=Package.resources
        let expected=root.deletingLastPathComponent().appendingPathComponent("Oryn.app/Contents/Resources")
        guard root.path.hasPrefix("/private/tmp/"),root.lastPathComponent=="root",
              WorkspacePath.resolved(root).path==root.path,!root.path.lowercased().contains("hourglass studio"),
              Package.env["ORYN_ISOLATED_PATH"]=="1",Package.env["ORYN_WORKSPACE"]==root.path,
              Package.env["HOME"]==home.path,WorkspacePath.resolved(home).path==home.path,
              resources.path==expected.path,WorkspacePath.resolved(resources).path==resources.path,
              Bundle.main.executableURL?.lastPathComponent=="Check",
              (try fm.contentsOfDirectory(atPath:root.path)).isEmpty else{throw Failure(reason:"isolated host required")}
        #if BASELINE141
        let build="141"
        #else
        let build="145"
        #endif
        try check(Bundle.main.bundleIdentifier=="studio.oryn.channel.preview.b"+build,"unexpected candidate version")
        // Only the disposable app copy gets a bootstrap. The real worker handles stdin/stdout directly.
        let tests=URL(fileURLWithPath:fm.currentDirectoryPath).appendingPathComponent("tests")
        let entry=resources.appendingPathComponent("production.py")
        let worker=resources.appendingPathComponent("rotation_worker.py")
        try fm.moveItem(at:entry,to:worker)
        defer{try? fm.removeItem(at:entry);try? fm.moveItem(at:worker,to:entry)}
        try fm.copyItem(at:tests.appendingPathComponent("rotation142.py"),to:entry)
        NSApplication.shared.setActivationPolicy(.accessory)
        let password=UUID().uuidString,url=root.deletingLastPathComponent().appendingPathComponent(UUID().uuidString+".keychain")
        var chain:SecKeychain?
        guard SecKeychainCreate(url.path,UInt32(password.utf8.count),password,false,nil,&chain)==errSecSuccess,let chain else{
            throw Failure(reason:"cannot create disposable keychain")
        }
        Direct.Vault.fixture=Direct.Vault(testService:"studio.oryn.fixture."+UUID().uuidString,chain:chain)
        defer{Portal.close();Direct.Vault.fixture=nil;SecKeychainDelete(chain)}
        let a=UUID().uuidString,r=UUID().uuidString
        secrets=[a,r]
        let initial:JSON=["accessHash":digest(a),"refreshHash":digest(r),"pids":[Int](),"denied":0,"tts":0,"failures":[Int]()]
        try JSONSerialization.data(withJSONObject:initial).write(to:issuer,options:.atomic)
        try Direct.storeOAuth(["access":a,"refresh":r,"expiry":Int(Date().timeIntervalSince1970)-30])
        #if !BASELINE141
        Direct.Vault.rotationProbe={interactive in
            if interactive{promptedWrite=true}else{silentWrites+=1}
            return nil
        }
        defer{Direct.Vault.rotationProbe=nil}
        #endif
        let recipe:JSON=["engine":"local","voice":"TestVoice_019","voiceModel":"eleven_v4","tts":"eleven","rate":220,
                         "presenter":home.appendingPathComponent("synthetic.jpg").path,"cloudTimeout":10]
        func prepared()throws->JSON{try Direct.prepared(recipe,voice:true,avatar:true)}
        func redo(_ row:JSON,_ text:String)throws->JSON{
            try call(["op":"redo","id":row["id"]!,"expectedPath":row["path"]!,"index":0,"line":text,"recipe":try prepared()])
        }
        func voices()throws->JSON{
            var payload=try Direct.elevenCredentials(speech:true,interactive:true,vault:Direct.Vault())
            payload["op"]="elevenVoices"
            return try call(payload,connect:true)
        }
        let topic:JSON=["title":"隔离轮换测试","shots":[["track":"avatar","line":"原片演示。"]]]
        let batch=try call(["op":"automate","autoTarget":1,"autoPullMonitor":false,"cruiseMode":0,
                            "sessionId":UUID().uuidString,"topics":[topic],"recipe":try prepared()])
        guard let report=batch["value"] as? JSON,report["complete"] as? Int==1,
              let first=(report["films"] as? [JSON])?.first,first["fallback"] as? Int==0,
              first["state"] as? String=="awaiting_human",fm.fileExists(atPath:first["path"] as! String) else{
            throw Failure(reason:"automate did not return one complete avatar film")
        }
        #if BASELINE141
        try check(try current()["refresh"] as? String==r,"141 unexpectedly persisted a new refresh")
        let failure=try redo(first,"修改后的台词。")
        let sync=try voices()
        for reply in [failure,sync]{
            try check(reply["kind"] as? String=="Fatal" && (reply["error"] as? String ?? "").contains("自动续期失败"),"old credential not rejected")
        }
        let log=try state()
        try check(log["denied"] as? Int==2 && (log["pids"] as! [Int]).count==1,"expected two 400 invalid_grant responses")
        print("REPRODUCED Build 141: automate 1/1, stale keychain, redo and elevenVoices both rejected with 400 invalid_grant")
        #else
        try audit(1,"automate 1/1")
        try expire()
        let result=try redo(first,"修改后的台词。")
        guard let revision=result["value"] as? JSON,revision["state"] as? String=="awaiting_human",
              revision["fallback"] as? Int==0,revision["path"] as? String != first["path"] as? String,
              fm.fileExists(atPath:revision["path"] as! String) else{throw Failure(reason:"redo failed")}
        try audit(2,"redo")
        let boardID="board_rotation",host:JSON=["id":"host","kind":"avatar","x":0,"y":0,"name":"主持人",
                         "line":"画布测试。","voice":"TestVoice_019","voiceModel":"eleven_v4","tts":"eleven"]
        let create=try call(["op":"canvas","action":"create","boardId":boardID])
        var board=create["value"] as! JSON
        board["nodes"]=[host]
        let save=try call(["op":"canvas","action":"save","boardId":boardID,"board":board])
        try check(save["ok"] as? Bool==true,"cannot save board")
        func render()throws->JSON{
            try expire()
            let ready=try CanvasModel.withCredentials([CanvasNode(host)!],edges:[],recipe:recipe)
            let answer=try call(["op":"canvas","action":"run","boardId":boardID,"nodeId":"host","recipe":ready])
            guard let value=answer["value"] as? JSON,let node=(value["nodes"] as? [JSON])?.first else{
                throw Failure(reason:"no board response")
            }
            return node
        }
        let failed=try render()
        try audit(3,"canvas.run injected video rejection")
        let wav=failed["audioPath"] as? String ?? ""
        try check(failed["state"] as? String=="failed" && !wav.isEmpty,"expected checkpointed video failure")
        let retry=try render()
        try audit(4,"canvas.run retry")
        try check(retry["state"] as? String=="ready" && retry["audioPath"] as? String==wav,"retry must reuse audio")
        try check(try state()["tts"] as? Int==3,"retry duplicated speech")
        try expire()
        let sync=try voices()
        try audit(5,"elevenVoices")
        try ElevenConnection.shared.accept(sync["value"] as! JSON,login:false)
        try check(ElevenConnection.shared.voices.first?["id"] as? String=="TestVoice_019","voice sync missing")
        try expire()
        let error=try redo(revision,"修改另一句。")
        try audit(6,"redo injected speech rejection")
        try check(error["ok"] as? Bool==false && error["kind"] as? String=="Fatal","expected top-level ok:false")
        try check(try state()["failures"] as? [Int]==[3,6],"fault injection records missing")
        print("PASS Build 145 cross-process 4/4 workflow plus ok:false, 6 distinct workers, 6 rotations, no extra TTS on retry")
        #endif
        try checkRedaction()
    }
    static func main(){
        do{try run()}catch let issue as Failure{print("FAIL Rotation142",issue.reason);exit(1)}
        catch{print("FAIL Rotation142",type(of:error));exit(1)}
    }
}
#endif
