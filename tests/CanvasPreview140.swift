import Foundation
import AppKit
import AVKit

// Run with swift21.sh and the isolated root produced by canvas_lock140.py.
@main @MainActor enum CanvasPreview140 {
    static func wait(_ test:()->Bool) {
        let end=Date().addingTimeInterval(20)
        while !test() && Date()<end {RunLoop.current.run(until:Date().addingTimeInterval(0.04))}
        precondition(test(),"timed out waiting for native playback")
    }
    static func main() throws {
        signal(SIGPIPE,SIG_IGN)
        let root=Package.home
        guard Package.env["ORYN_ISOLATED_PATH"]=="1",Package.env["ORYN_WORKSPACE"]==root.path,
              root.lastPathComponent=="root",root.path.lowercased().contains("hourglass studio")==false else{exit(64)}
        NSApplication.shared.setActivationPolicy(.accessory)
        let m=ChannelModel(),c=m.canvas
        defer{Portal.close()}
        wait{m.ready && m.files.count==1 && m.shots.count==2}
        let film=m.files[0],profile=m.recipes.channelId
        m.navigate(3)
        c.attach(m)
        wait{!c.busy && c.nodes.count==3}
        c.pick("out")
        let row=c.current!
        precondition(row.kind == .sequence && row.text("filmId")==film.id && row.text("assetPath").isEmpty)
        func play(_ title:String) {
            c.note=""
            c.preview(row)
            wait{c.viewing || !c.note.isEmpty}
            guard let p=c.movie,c.viewing else {
                print("FAIL",title,c.note);fflush(stdout);exit(1)
            }
            p.isMuted=true
            wait{p.currentItem?.status == .readyToPlay}
            let url=(p.currentItem?.asset as? AVURLAsset)?.url
            precondition(url?.path==film.path)
            p.play()
            wait{p.currentTime().seconds>0.15}
            p.pause();c.viewing=false
            print("PASS",title,film.id,p.currentTime().seconds)
            fflush(stdout)
        }
        m.files=[]
        play("pending list refresh")
        precondition(film.path.contains("/rev-"))
        let primary=root.appendingPathComponent("Films/"+film.id+"/film.mp4").path
        precondition(LocalMedia.file(primary) != nil)
        m.files=[Film(["id":film.id,"path":primary])]
        play("stale list prefers latest revision")
        precondition(m.recipes.createChannel(clone:true))
        wait{m.ready && m.recipes.channelId != profile && m.files.isEmpty}
        m.navigate(3)
        play("cross-channel preview without switching owner")
        precondition(m.files.isEmpty && m.film==nil && m.recipes.channelId != profile)
        c.preview(row)
        c.pick("take0")
        var drained=false
        Portal.submit(["op":"get","id":film.id]){_ in drained=true}
        wait{drained}
        precondition(!c.viewing && c.movie==nil)
        print("PASS delayed reply ignored after selecting another node")
    }
}
