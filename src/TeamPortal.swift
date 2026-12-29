import Foundation
import Darwin
typealias JSON=[String:Any]

private final class Request {
    let process=Process(), input=Pipe(), output=Pipe()
    init(_ mode:String) throws {
        process.executableURL=URL(fileURLWithPath:Package.python)
        process.arguments=Package.args(Package.home.path)+[mode]
        process.environment=Package.env
        process.standardInput=input
        process.standardOutput=output
        try process.run()
    }
    func end(){
        guard process.isRunning else{return}
        let id=process.processIdentifier
        guard id>1 else{return}
        let group=getpgid(id)==id
        kill(group ? -id:id,SIGTERM)
        DispatchQueue.global().asyncAfter(deadline:.now()+1.5){ [self] in
            if group && getpgid(id)==id {kill(-id,SIGKILL)}
            else if process.isRunning {kill(id,SIGKILL)}
            else if group && kill(-id,0)==0 {kill(-id,SIGKILL)}
        }
    }
}
private final class Lane {
    let mode:String, queue:DispatchQueue
    private var current:Request?
    private var epoch=0
    var ticket:Int{lock.lock();defer{lock.unlock()};return epoch}
    private let lock=NSLock()
    init(_ mode:String){self.mode=mode;queue=DispatchQueue(label:"studio.oryn"+mode,qos:.userInitiated)}
    func warm(){
        queue.async{ [self] in
            lock.lock();defer{lock.unlock()}
            if current==nil{current=try? Request(mode)}
        }
    }
    func close(){lock.lock();epoch+=1;let worker=current;current=nil;lock.unlock();worker?.end()}
    func perform(_ payload:JSON, timeout:Double,ticket:Int)throws->JSON{
        lock.lock()
        guard ticket==epoch else{lock.unlock();throw CocoaError(.userCancelled)}
        let worker:Request
        do{
            if let old=current,old.process.isRunning {worker=old}
            else {worker=try Request(mode);current=worker}
        }catch{lock.unlock();throw error}
        lock.unlock()
        let timer=DispatchSource.makeTimerSource(queue:DispatchQueue.global())
        // Cruise owns its explicit stop and per-service deadlines. A transport timer
        // must not abort an overnight wait just as a new set of topics arrives.
        timer.schedule(deadline:timeout>0 ? .now()+timeout : .distantFuture)
        timer.setEventHandler{[weak self,weak worker] in
            guard let self,let worker else{return}
            self.lock.lock()
            if self.current===worker {self.current=nil;worker.end()}
            self.lock.unlock()
        }
        timer.resume()
        defer{timer.cancel()}
        do {
            try worker.input.fileHandleForWriting.write(contentsOf:JSONSerialization.data(withJSONObject:payload)+Data([10]))
            var bytes=Data()
            repeat {
                let piece=worker.output.fileHandleForReading.availableData
                if piece.isEmpty || bytes.count+piece.count>32_000_000 {throw CocoaError(.fileReadCorruptFile)}
                bytes.append(piece)
            } while bytes.last != 10
            guard let response=try JSONSerialization.jsonObject(with:bytes) as? JSON else{throw CocoaError(.fileReadCorruptFile)}
            if mode=="--job"{lock.lock();current=nil;lock.unlock()}
            return response
        }catch{
            close()
            if mode=="--job"{
                let end=ProcessInfo.processInfo.systemUptime+2
                while worker.process.isRunning && ProcessInfo.processInfo.systemUptime<end{usleep(10000)}
            }
            throw error
        }
    }
}
enum Portal {
    private static let reader=Lane("--read"),writer=Lane("--write"),job=Lane("--job"),subscriptions=Lane("--job"),analysis=Lane("--job")
    private static let boardsLock=NSLock()
    private static var boards=[String:Lane]()
    private static func boardLane(_ key:String)->Lane {
        boardsLock.lock();defer{boardsLock.unlock()}
        if let lane=boards[key]{return lane}
        let lane=Lane("--job")
        boards[key]=lane
        return lane
    }
    static func stopCanvas(boardId:String){boardLane(boardId).close()}
    static func warm(){reader.warm();writer.warm()}
    static func stop(){job.close()}
    static func close(){
        reader.close();writer.close();job.close();subscriptions.close();analysis.close()
        boardsLock.lock();let opened=Array(boards.values);boards.removeAll();boardsLock.unlock()
        for lane in opened{lane.close()}
    }
    static func submit(_ q:JSON,then:@escaping(JSON)->Void) {
        let op=q["op"] as? String ?? ""
        let boardId=q["boardId"] as? String ?? (q["board"] as? JSON)?["id"] as? String ?? ""
        let lane=op=="canvas" ? boardLane(boardId) : op=="monitor" ? subscriptions : ["feedback","styleClone"].contains(op) ? analysis :
            ["list","get","readiness"].contains(op) ? reader:(op=="save" ? writer:job)
        let ticket=lane.ticket
        lane.queue.async {
            let automatic=op=="automate"
            let renderingBoard=op=="canvas" && ["run","runAll"].contains(q["action"] as? String ?? "")
            let activity = lane===job || renderingBoard ? ProcessInfo.processInfo.beginActivity(
                options:[.userInitiated,.idleSystemSleepDisabled],
                reason:automatic ? "自动化生产与定时巡检":renderingBoard ? "画布渲染":"制作本批成片") : nil
            defer{ if let activity{ProcessInfo.processInfo.endActivity(activity)} }
            let result:JSON
            do {result=try lane.perform(q,timeout:lane===reader ? 6:lane===writer ? 12:automatic ? 0:8*3600,ticket:ticket)}
            catch{result=["ok":false,"error":"后台已停止，可重新打开工单"]}
            DispatchQueue.main.async{then(result)}
        }
    }
}
