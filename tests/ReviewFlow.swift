import Combine
import SwiftUI
import AppKit
import AVKit
@main @MainActor enum ReviewFlow {
 static func main() throws {
    signal(SIGPIPE,SIG_IGN)
    let app=NSApplication.shared
    app.setActivationPolicy(.accessory)
    let viewModel=ChannelModel()
    let frame=NSRect(x:0,y:0,width:1260,height:820)
    let win=NSWindow(contentRect:frame,styleMask:[.borderless],backing:.buffered,defer:false)
    let view=NSHostingView(rootView:ReviewPane(m:viewModel))
    view.frame=frame
    win.contentView=view
    var phase=0
    let clock=Date()
    var seen=Set<String>()
    win.orderFront(nil)
    let timer=Timer.publish(every:0.075,on:.main,in:.default).autoconnect().sink{_ in
       let m=viewModel
       m.player?.isMuted=true
       if !m.message.isEmpty || Date().timeIntervalSince(clock)>105{print("FAIL",phase,m.message,m.status);Portal.close();exit(1)}
       switch phase {
       case 0:
          if m.tab==2 && m.pending.count==4 && !m.shots.isEmpty{m.playBatch();phase=1}
       case 1:
          if let film=m.film,(m.player?.currentTime().seconds ?? 0)>0.1{seen.insert(film.id)}
          if !m.reviewing {
             print("PLAYED",seen.count,m.status);precondition(seen.count==4)
             m.select(m.files[1]);phase=2
          }
       case 2:
          if m.shots.count>=5{m.seek(4);m.visualChange="散热片特写，展示热量传导";m.redo(4);phase=3}
       case 3:
          if !m.busy && m.index==4 && m.shots.count>=5 && m.film!.path.contains("/rev-"){print(m.status);m.approve(true);phase=4}
       case 4:
          if !m.busy && m.files.count==4 && m.pending.isEmpty {print("PASS",m.status);Portal.close();exit(0)}
       default:break
       }
    }
    withExtendedLifetime((timer,win)){app.run()}
 }
}
