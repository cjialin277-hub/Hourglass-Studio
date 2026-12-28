import Foundation
import AppKit
// Non-mutating application probe. A workspace under the regular user library is never selected.
enum Performance {
    static var measuring:Bool {CommandLine.arguments.contains("--measure-idle") && Package.env["ORYN_WORKSPACE"] != nil}
    static func idle(){
        DispatchQueue.main.asyncAfter(deadline:.now()+4){
            let start=clock(), now=ProcessInfo.processInfo.systemUptime
            print("IDLE_START",getpid())
            fflush(stdout)
            DispatchQueue.main.asyncAfter(deadline:.now()+60){
                let elapsed=ProcessInfo.processInfo.systemUptime-now
                let cpu=Double(clock()-start)/Double(CLOCKS_PER_SEC)
                print("IDLE_RESULT",elapsed,cpu,cpu*100/elapsed)
                fflush(stdout)
                NSApp.terminate(nil)
            }
        }
    }
}
