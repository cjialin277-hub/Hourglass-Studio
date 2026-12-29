import Foundation
import AppKit
@main @MainActor struct CanvasCheck {
    static func main()throws {
        signal(SIGPIPE,SIG_IGN)
        guard Package.env["ORYN_ISOLATED_PATH"]=="1",Package.env["ORYN_WORKSPACE"]==Package.home.path,Package.home.deletingLastPathComponent().lastPathComponent=="CanvasCheck",Package.home.lastPathComponent=="root" else{exit(64)}
        let m=ChannelModel(),canvas=m.canvas
        func wait(){
            let end=Date().addingTimeInterval(10)
            while canvas.busy || canvas.saving {
                if Date()>end {print("timeout",canvas.note);exit(2)}
                RunLoop.current.run(until:Date().addingTimeInterval(0.025))
            }
        }
        defer{Portal.close()}
        canvas.attach(m);wait()
        guard !canvas.boardId.isEmpty else{print("board open failed",canvas.note);exit(2)}
        let bid=canvas.boardId
        canvas.add(.script)
        let script=canvas.selected
        canvas.set("line","测试一",id:script)
        canvas.flush()
        canvas.set("line","在保存过程中继续编辑",id:script)
        wait()
        precondition(canvas.current?.text("line")=="在保存过程中继续编辑" && !canvas.dirty)
        canvas.add(.image);let image=canvas.selected
        canvas.add(.character);let actor=canvas.selected
        precondition(canvas.connect(image,actor,.image))
        precondition(!canvas.connect(actor,image,.image) && canvas.note.contains("循环"))
        precondition(canvas.connect(script,image,.script))
        canvas.add(.video);let video=canvas.selected
        precondition(canvas.connect(actor,video,.image) && !canvas.connect(actor,video,.image))
        canvas.add(.stage);let a=canvas.selected
        canvas.add(.stage);let b=canvas.selected
        canvas.add(.sequence);let output=canvas.selected
        precondition(canvas.connect(a,output,.audio) && canvas.connect(b,output,.audio))
        precondition(canvas.connect(video,output,.video))
        let first=canvas.incoming(output,.audio)[0]
        canvas.reorder(first,1)
        canvas.arrange()
        canvas.flush();wait()
        precondition(canvas.incoming(output,.audio).last?.from==a && !canvas.dirty)
        canvas.create();wait()
        precondition(canvas.boardId != bid && canvas.nodes.isEmpty)
        canvas.open(bid);wait()
        precondition(canvas.nodes.count==7 && canvas.edges.count==6 && canvas.incoming(output,.audio).last?.from==a)
        canvas.disconnect(first)
        canvas.flush();wait()
        precondition(canvas.edges.count==5 && !canvas.busy)
        canvas.add(.avatar);let host=canvas.selected
        let node=canvas.current!
        precondition(CanvasKind.allCases.count==7 && node.kind.inputs.count==3)
        precondition(Set(node.kind.inputs.map{node.port($0,out:false).y}).count==3)
        precondition(canvas.connect(script,host,.script) && canvas.connect(actor,host,.image))
        precondition(canvas.connect(a,host,.audio) && !canvas.connect(b,host,.audio))
        precondition(!canvas.connect(image,host,.image) && canvas.connect(host,output,.video) && canvas.connect(host,output,.audio))
        canvas.add(.avatar);let second=canvas.selected
        precondition(!canvas.connect(host,second,.audio))
        canvas.remove()
        canvas.flush();wait()
        canvas.open(bid);wait()
        precondition(canvas.nodes.count==8 && canvas.incoming(host).count==3 && !canvas.dirty)
        print("PASS native canvas controller and offline worker: all seven node kinds, separate avatar inputs, typed audio source, pending edits persisted, cycle and duplicate rejection, audio order, layout, multi-board switch, reopen and disconnect")
    }
}
