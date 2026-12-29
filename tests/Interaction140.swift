import AppKit
import Foundation
import Security

#if KEYCHAIN_TEST
/// Real disposable keychain, synthetic permission failures. Daily caps are zero.
@main @MainActor enum Interaction140 {
    static func wait(_ label:String,_ timeout:Double=25,until condition:()->Bool){
        let end=Date().addingTimeInterval(timeout)
        while !condition() && Date()<end { RunLoop.current.run(until:Date().addingTimeInterval(0.06)) }
        precondition(condition(),"timeout: "+label)
    }
    static func main() throws{
        signal(SIGPIPE,SIG_IGN)
        let root=Package.home
        guard Package.env["ORYN_ISOLATED_PATH"]=="1", Package.env["ORYN_WORKSPACE"]==root.path, root.lastPathComponent=="root",
              !FileManager.default.fileExists(atPath:root.appendingPathComponent("Monitor").path) else{exit(64)}
        NSApplication.shared.setActivationPolicy(.accessory)
        let url=root.deletingLastPathComponent().appendingPathComponent(UUID().uuidString+".keychain")
        let password=UUID().uuidString
        var chain:SecKeychain?
        guard SecKeychainCreate(url.path, UInt32(password.utf8.count),password,false,nil,&chain)==errSecSuccess,let chain else{exit(2)}
        Direct.Vault.fixture=Direct.Vault(testService:"studio.oryn.fixture."+UUID().uuidString,chain:chain)
        defer{Portal.close();Direct.Vault.readProbe=nil;Direct.Vault.fixture=nil;SecKeychainDelete(chain)}
        let m=ChannelModel(),vault=Direct.Vault(),key=UUID().uuidString
        let monitor=m.monitor
        wait("startup"){m.ready && !monitor.working && !monitor.routes.isEmpty}
        m.topics="光纤如何传输信号？ | 光线在纤芯内反射。\n镜子为什么能成像？ | 反射使光线改变方向。"
        monitor.perform("caps",["dailyCap":0,"channelCap":0])
        wait("no network"){!monitor.working}
        precondition(monitor.dailyCap==0 && monitor.channelCap==0)
        let src:JSON=["id":"src_acl","label":"模拟","routeId":"bilibili.search","query":"芯片",
                      "intervalMinutes":720,"enabled":true,"autoEnqueue":true]
        monitor.perform("save",["source":src])
        wait("source"){!monitor.working && monitor.enabled.count==1}
        let missing=try Direct.monitorKey(interactive:true)
        precondition(missing==nil)
        do { _=try FeedbackSheet.syncKey();preconditionFailure() }
        catch {precondition(error.localizedDescription.contains("配置"))}
        try vault.store(key,Direct.tikhubService)
        precondition(vault.contains(Direct.tikhubService))
        var calls=[(String,Bool)]()
        var denial:OSStatus?=errSecInteractionNotAllowed
        Direct.Vault.readProbe={service,interactive in
            calls.append((service,interactive))
            return denial
        }
        func expect(_ foreground:Bool,_ endpoint:String=Direct.tikhubService) {
            precondition(calls.count==1 && calls[0].0==endpoint && calls[0].1==foreground)
            calls.removeAll()
        }
        monitor.tick()
        expect(false)
        precondition(!monitor.working && monitor.note.contains("解锁") && m.message.isEmpty)
        for id in [nil,"src_acl"] as [String?] {
            monitor.poll(force:true,id:id)
            expect(true)
            precondition(!monitor.working && monitor.note.contains("解锁") && m.message.contains("钥匙串"))
            m.message=""
        }
        do {_=try FeedbackSheet.syncKey();preconditionFailure()}
        catch {precondition(error.localizedDescription.contains("解锁"))}
        expect(true)
        m.start()
        expect(true)
        precondition(!m.busy && !m.automating && m.message.contains("解锁") && m.status.contains("解锁"))
        m.message=""
        m.recipes.draft.engine="api";m.recipes.draft.model="fixture";m.recipes.draft.service=Direct.names[0]
        m.start()
        expect(true,Direct.urls[0])
        precondition(!m.automating && m.message.contains("解锁"))
        m.message="";m.recipes.draft.engine="local";m.recipes.draft.service=nil;m.recipes.draft.model=""
        denial=errSecUserCanceled
        do{_=try FeedbackSheet.syncKey();preconditionFailure()}
        catch{precondition(error.localizedDescription.contains("取消"))}
        expect(true)
        denial=nil
        let received=try FeedbackSheet.syncKey()
        precondition(received==key)
        expect(true)
        print("PASS ACL: manual all, single, sync, automation and writing request interaction. Timer silent. Missing, denied, canceled and saved distinguished.")
        fflush(stdout)
        var loaded=false
        Portal.submit(["op":"feedback","action":"list","channelId":m.recipes.channelId]){result in
            let v=result["value"] as! JSON, rows=v["detailRoutes"] as! [JSON]
            let names=FeedbackSheet.platformNames(routes:rows,labels:v["platformLabels"] as! [String])
            precondition(rows.count>=18 && names.count>=20)
            for row in rows {
                let slug=row["slug"] as! String,label=row["label"] as! String
                precondition(names.contains(label) && label != slug)
                for item in [slug,label] {
                    precondition(FeedbackSheet.availableRoutes(rows,platform:item).contains{$0["id"] as? String==row["id"] as? String})
                }
            }
            print("PASS native menu and reverse route lookup",rows.count,names.joined(separator:", "))
            loaded=true
        }
        wait("feedback"){loaded}
        // No HTTP connection is allowed: the disposable workspace has a zero budget.
        m.start()
        expect(true)
        precondition(m.busy && m.automating && m.lastSeenPolls==0)
        let session=m.automationSession
        func status(_ phase:String,_ n:Int,_ token:String?=nil){
            m.updateAutomation(["phase":phase,"sessionId":token ?? session,"polls":n,"complete":0,"target":4])
        }
        status("waiting",0)
        status("producing",99,"old-session")
        precondition(m.lastSeenPolls==0)
        let itemURL=root.appendingPathComponent("Monitor/items.json")
        var items=[JSON]()
        for n in 1...2 {
            let name="补入第\(n)题"
            let previous=try String(contentsOf:m.topicURL,encoding:.utf8)
            try (previous+"\n"+name).write(to:m.topicURL,atomically:true,encoding:.utf8)
            items.append(["id":"post-\(n)","channelId":m.recipes.channelId,"sourceId":"src_acl",
                          "enqueued":true,"enqueuedAt":Int(Date().timeIntervalSince1970),"topicKey":"item-\(n)","title":name])
            try JSONSerialization.data(withJSONObject:["items":items]).write(to:itemURL,options:.atomic)
            if n==1{monitor.refresh()}
            status(n==1 ? "waiting":"producing",n)
            precondition(m.topics.contains(name) && m.lastSeenPolls==n)
            wait("poll \(n)"){!monitor.working && monitor.today==n}
            precondition(m.automating)
            status("waiting",n)
            precondition(!monitor.working)
        }
        print("PASS waiting -> waiting, waiting -> producing, stale session, coalesced status refresh and duplicate snapshots",monitor.summary)
        fflush(stdout)
        wait("stop at exhaustion",180){!m.busy}
        precondition(calls.isEmpty && !m.automating && monitor.dailyUsed==0 && m.message.isEmpty)
        wait("finished"){!monitor.working}
        let files=FileManager.default.enumerator(at:root,includingPropertiesForKeys:nil)!
        for case let f as URL in files where ["txt","json","sqlite3"].contains(f.pathExtension) {
            let bytes=try Data(contentsOf:f)
            precondition(bytes.range(of:Data(key.utf8))==nil)
        }
        print("PASS one prefetch, zero unattended key reads, zero paid requests, no persisted key. Completed",m.automationComplete)
    }
}
#endif
