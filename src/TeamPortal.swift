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
        timer.schedule(deadline:.now()+timeout)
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
    private static let reader=Lane("--read"),writer=Lane("--write"),job=Lane("--job")
    static func warm(){reader.warm();writer.warm()}
    static func stop(){job.close()}
    static func close(){reader.close();writer.close();job.close()}
    static func submit(_ q:JSON,then:@escaping(JSON)->Void) {
        let op=q["op"] as? String ?? ""
        let lane=["list","get","readiness"].contains(op) ? reader:(op=="save" ? writer:job)
        let ticket=lane.ticket
        lane.queue.async {
            let activity = lane===job ? ProcessInfo.processInfo.beginActivity(options:[.userInitiated,.idleSystemSleepDisabled],reason:"制作本批成片") : nil
            defer{ if let activity{ProcessInfo.processInfo.endActivity(activity)} }
            let result:JSON
            do {result=try lane.perform(q,timeout:lane===reader ? 6:lane===writer ? 12:8*3600,ticket:ticket)}
            catch{result=["ok":false,"error":"后台已停止，可重新打开工单"]}
            DispatchQueue.main.async{then(result)}
        }
    }
}
