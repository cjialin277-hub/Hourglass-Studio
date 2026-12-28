import Combine
import AppKit
import SwiftUI
import Security

@main @MainActor enum OpenBox {
 static func main() throws {
    signal(SIGPIPE,SIG_IGN)
    let dest=Package.home.deletingLastPathComponent().appendingPathComponent("result")
    try FileManager.default.createDirectory(at:dest,withIntermediateDirectories:true)
    #if KEYCHAIN_TEST
    let vault=dest.appendingPathComponent(UUID().uuidString+".keychain")
    let pass=UUID().uuidString
    var kc:SecKeychain?
    let code=SecKeychainCreate(vault.path,UInt32(pass.utf8.count),pass,false,nil,&kc)
    guard code==errSecSuccess,let chain=kc else{print("KEYCHAIN_CREATE",code);exit(2)}
    let box=Direct.Vault(testService:"studio.oryn.tests."+UUID().uuidString,chain:chain)
    Direct.Vault.fixture=box
    let fm=FileManager.default
    let storeRoot=dest.appendingPathComponent("configs")
    let store=RecipeStore(root:storeRoot)
    let aKey="placeholder-model",vKey="placeholder-voice",cKey="placeholder-creative"
    for (name,key) in [(Direct.voiceService,vKey),(Direct.creativeService,cKey)]{
        let form=MediaAccess()
        form.input=key
        var changed=false
        form.save(name){changed=true}
        precondition(changed && form.exists && form.input.isEmpty && box.contains(name))
        precondition((try? box.read(name))==key)
    }
    for writer in ["local","opencode"]{
        store.draft.engine=writer;store.draft.model=""
        store.draft.service=nil;store.draft.motionEngine="api";store.draft.motionModel="animation"
        store.draft.aspect="9:16"
        try Direct.configure(store,service:Direct.names[0],key:aKey,writingModel:nil)
        let copy=RecipeStore(root:storeRoot)
        precondition(copy.persisted && copy.draft.engine==writer && copy.draft.motionEngine=="api" && copy.draft.model.isEmpty)
        precondition(copy.recipe["aspect"] as? String=="9:16")
    }
    print("PASS API motion-only with local / CLI writers, portrait recipe saved and reloaded")
    var manual:JSON=["engine":"api","model":"writer","motionEngine":"","apiBase":Direct.urls[0],"presenter":"virtual-presenter.jpg","tts":"eleven"]
    let plan=ChannelModel.manual([["title":"  ","summary":"仅简介"]],[DraftShot(line:" ",track:"card"),DraftShot(line:"光的折射",track:"code",visual:"水面")],recipe:&manual)
    precondition(plan[0]["title"] as? String=="光的折射" && manual["engine"] as? String=="local")
    precondition(manual["motionEngine"] as? String=="api" && manual["motionModel"] as? String=="writer")
    let prepared=try Direct.prepared(manual,includeWriting:false,voice:true,avatar:true)
    let redo=try Direct.prepared(manual,includeWriting:false,includeMotion:false,avatar:true)
    precondition(redo["_creativeToken"] as? String==cKey && redo["_apiKey"]==nil && redo["_elevenKey"]==nil)
    let child=Process(), input=Pipe()
    child.standardInput=input;child.executableURL=URL(fileURLWithPath:Package.python)
    child.arguments=["-ISBu","-c","""
import sys,json,os
sys.path.insert(0,sys.argv[1])
import providers as p
q=json.load(sys.stdin)
assert not any(os.getenv(key) for key in ('ELEVENLABS_API_KEY','ELEVENLABS_CREATIVE_TOKEN'))
assert p._token(q,'_elevenKey','ELEVENLABS_API_KEY')=='placeholder-voice'
assert p._token(q,'_creativeToken','ELEVENLABS_CREATIVE_TOKEN')=='placeholder-creative'
assert q['_apiKey']=='placeholder-model'
print('PASS isolated Keychain > settings save action > prepared > private stdin > bundled providers._token')
""",Package.resources.path]
    try child.run()
    try input.fileHandleForWriting.write(contentsOf:JSONSerialization.data(withJSONObject:prepared))
    try input.fileHandleForWriting.close()
    child.waitUntilExit();precondition(child.terminationStatus==0)
    let disk=try String(contentsOf:storeRoot.appendingPathComponent("ChannelRecipes.json"),encoding:.utf8)
    precondition(![aKey,vKey,cKey].contains{disk.contains($0)})
    for name in [Direct.urls[0],Direct.voiceService,Direct.creativeService]{
        try box.remove(name);precondition(!box.contains(name))
    }
    precondition((try? Direct.prepared(manual,includeWriting:false,includeMotion:false,voice:true))==nil)
    print("PASS manual no-title resolves first spoken line, inherits motion model, least required keys, zero secrets in recipe")
    let root=dest.appendingPathComponent("internal")
    let dir=root.appendingPathComponent("Films/old")
    try fm.createDirectory(at:dir,withIntermediateDirectories:true)
    let one=dir.appendingPathComponent("one.mp4"),two=dir.appendingPathComponent("two.mp4")
    let link=dest.appendingPathComponent("link"), external=dest.appendingPathComponent("copy.mp4")
    try Data("old".utf8).write(to:one);try Data("new".utf8).write(to:two)
    try fm.createSymbolicLink(at:link,withDestinationURL:dir)
    let linked=dest.appendingPathComponent("linked.mp4")
    try fm.createSymbolicLink(at:linked,withDestinationURL:one)
    let hard=dest.appendingPathComponent("hard.mp4")
    try fm.linkItem(at:one,to:hard)
    for item in [one,two,dir.appendingPathComponent("extra.mp4"),linked,hard,link.appendingPathComponent("new.mp4")]{
        precondition((try? ChannelModel.copyMovie(from:two,to:item,root:root))==nil)
    }
    try Data("old".utf8).write(to:external)
    var injected=false
    do{try ChannelModel.copyMovie(from:two,to:external,root:root){_,_ in injected=true;throw CocoaError(.fileWriteOutOfSpace)}}catch{}
    let leftovers=try fm.contentsOfDirectory(atPath:dest.path)
    precondition(injected && !leftovers.contains{$0.hasSuffix(".tmp")})
    precondition((try? Data(contentsOf:external))==Data("old".utf8))
    try ChannelModel.copyMovie(from:two,to:external,root:root)
    precondition((try? Data(contentsOf:external))==Data("new".utf8) && (try? Data(contentsOf:one))==Data("old".utf8))
    print("PASS export rejected self, neighbor, new internal, symlink leaf/parent, hard link, fault cleanup and external replacement")
    let fake=["HOME":dest.path,"PATH":"/usr/bin:/bin","ORYN_WORKSPACE":root.path]
    precondition(Package.searchPath(fake).contains(dest.path+"/.opencode/bin"))
    precondition(!Package.searchPath(fake.merging(["ORYN_ISOLATED_PATH":"1"]){_,n in n}).contains(".opencode/bin"))
    precondition(Package.normalized("/tmp/test").path=="/private/tmp/test")
    precondition(Package.normalized("/var/folders").path=="/private/var/folders")
    precondition(WorkspacePath.resolved(URL(fileURLWithPath:"/tmp")).path=="/private/tmp")
    precondition(!Package.validMigrated(root.path))
    if let clone=Package.env["TEST_CLONE"]{
        let migrated=RecipeStore(root:URL(fileURLWithPath:clone))
        precondition(Package.validMigrated(clone) && migrated.persisted)
        print("PASS migrated clone selection + native RecipeStore",migrated.channel,migrated.seconds,migrated.draft.aspect ?? "")
    }
    print("PASS CLI search honors custom workspace and explicit isolation, system alias normalization")
    let a=Direct.urls[0],b=Direct.urls[1]
    try box.store("placeholder-one",a)
    let first=try box.read(a)
    precondition(first=="placeholder-one" && (try? box.read(b))==nil)
    try box.store("placeholder-two",a)
    let second=try box.read(a)
    precondition(second=="placeholder-two")
    try box.remove(a)
    precondition((try? box.read(a))==nil && (try? box.store("x","https://invalid.invalid"))==nil)
    print("PASS isolated Keychain add/read/update/delete, foreign service and unknown host rejected")
    #endif
    let app=NSApplication.shared
    app.setActivationPolicy(.accessory)
    let start=Date()
    let m=ChannelModel()
    let frame=NSRect(x:0,y:0,width:1200,height:740)
    let win=NSWindow(contentRect:frame,styleMask:[.borderless],backing:.buffered,defer:false)
    let view=NSHostingView(rootView:Studio(m:m))
    view.sizingOptions=[];view.frame=frame;win.contentView=view
    win.orderFront(nil)
    var phase=0
    let timer=Timer.publish(every:0.1,on:.main,in:.default).autoconnect().sink{_ in
       if !m.message.isEmpty || Date().timeIntervalSince(start)>68{print("FAIL",phase,m.message,m.status,m.readiness);Portal.close();exit(1)}
       switch phase {
       case 0:
          if m.ready && m.files.isEmpty{
             print("READY",m.readiness,Date().timeIntervalSince(start))
             view.layoutSubtreeIfNeeded()
             if let rep=view.bitmapImageRepForCachingDisplay(in:view.bounds){
                 view.cacheDisplay(in:view.bounds,to:rep)
                 try? rep.representation(using:.png,properties:[:])?.write(to:dest.appendingPathComponent("welcome.png"))
             }
             let settings=NSHostingView(rootView:SettingsPane(m:m).background(Color.white).environment(\.colorScheme,.light))
             settings.frame=NSRect(x:0,y:0,width:458,height:560)
             let panel=NSWindow(contentRect:settings.frame,styleMask:[.borderless],backing:.buffered,defer:false)
             panel.contentView=settings;panel.orderFront(nil);settings.layoutSubtreeIfNeeded()
             if let rep=settings.bitmapImageRepForCachingDisplay(in:settings.bounds){
                 settings.cacheDisplay(in:settings.bounds,to:rep)
                 try? rep.representation(using:.png,properties:[:])?.write(to:dest.appendingPathComponent("settings.png"))
             }
             panel.orderOut(nil)
             m.sample();phase=1
          }
       case 1:
          if !m.busy && m.tab==2 && m.pending.count==1 && !m.shots.isEmpty{
             let seconds=Date().timeIntervalSince(start)
             print("PASS sample",seconds,m.status)
             precondition(seconds<60)
             view.layoutSubtreeIfNeeded()
             if let rep=view.bitmapImageRepForCachingDisplay(in:view.bounds){
                 view.cacheDisplay(in:view.bounds,to:rep)
                 try? rep.representation(using:.png,properties:[:])?.write(to:dest.appendingPathComponent("review.png"))
             }
             m.exportDraft(m.pending[0],dest);phase=2
          }
       case 2:
          if !m.busy{print("PASS draft",m.status);Portal.close();exit(0)}
       default:break
       }
    }
    withExtendedLifetime((timer,win)){app.run()}
 }
}
