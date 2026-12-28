import Combine
import SwiftUI
import AppKit
import AVKit
@main @MainActor enum ChannelFlow137 {
 static func main() throws {
    signal(SIGPIPE,SIG_IGN)
    let app=NSApplication.shared
    app.setActivationPolicy(.accessory)
    let m=ChannelModel()
    let frame=NSRect(x:0,y:0,width:1260,height:820)
    let win=NSWindow(contentRect:frame,styleMask:[.borderless],backing:.buffered,defer:false)
    let view=NSHostingView(rootView:Studio(m:m))
    view.sizingOptions=[];view.frame=frame;win.contentView=view;win.orderFront(nil)
    let pool=(1...10).map{"科普第"+String($0)+"讲。"}
    var phase=0
    let clock=Date()
    let root=Package.home, fm=FileManager.default
    let flag=root.appendingPathComponent("blocked")
    let motion=root.appendingPathComponent("motion")
    let timer=Timer.publish(every:0.1,on:.main,in:.default).autoconnect().sink{_ in
        m.player?.isMuted=true
        if !m.message.isEmpty || Date().timeIntervalSince(clock)>230{
            print("FAIL",phase,m.message,m.status,m.readiness);Portal.close();exit(1)
        }
        switch phase {
        case 0:
            if m.ready {
                print("READY",m.readiness);fflush(stdout)
                precondition(m.sampleVoice=="Tingting")
                m.topics=pool.joined(separator:"\n");m.start();phase=1
            }
        case 1:
            if !m.busy && m.pending.count==4 {
                let result=m.pending.map{$0.title}
                precondition(result==Array(pool.prefix(4)))
                print("PASS batch one",result,m.status);fflush(stdout)
                m.navigate(0);m.start();phase=2
            }
        case 2:
            if !m.busy && m.pending.count==8{
                let result=m.pending.prefix(4).map{$0.title}
                precondition(result==Array(pool[4..<8]) && m.status.contains("跳过已完成 4 题"))
                print("PASS same pool batch two",result,m.status);fflush(stdout)
                m.navigate(0);m.topics=" | 服务器怎样工作？";m.newPlan()
                m.recipes.draft.engine="opencode";m.recipes.draft.model="local-animation-stub"
                m.draft[0].track="code";m.draft[0].visual="主机机柜";m.start(true);phase=3
            }
        case 3:
            if !m.busy && m.pending.count==9 && !m.shots.isEmpty && m.film?.title=="服务器怎样工作？"{
                precondition(m.shots[0]["mode"] as? String=="code" && fm.fileExists(atPath:motion.path))
                precondition((m.shots[0]["code"] as? String)?.contains("miniServer")==true)
                print("PASS title-free manual with model inherited, visual verified by local CLI fixture",m.status);fflush(stdout)
                m.navigate(0);m.topics="中断测试";m.start(false,one:true);phase=4
            }
        case 4:
            if fm.fileExists(atPath:flag.path){Portal.stop();phase=5}
        case 5:
            if !m.busy && m.status.contains("已标记失败"){
                print("PASS Portal.stop recovered",m.status)
                precondition(m.pending.count==9 && (try? fm.contentsOfDirectory(atPath:root.appendingPathComponent("Films").path))?.count==9)
                print("PASS GUI start x2 + manual + stop",Date().timeIntervalSince(clock))
                Portal.close();exit(0)
            }
        default:break
        }
    }
    withExtendedLifetime((timer,win)){app.run()}
 }
}
