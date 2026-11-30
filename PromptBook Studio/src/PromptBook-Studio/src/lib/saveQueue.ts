export type SaveState='unsaved'|'saving'|'saved'|'failed'|'conflict';
export function isConflictError(e:unknown):boolean{
  const s=String(e instanceof Error?e.message:e);
  return /conflict|指纹|external|外部修改/i.test(s);
}
export class SaveQueue{
  private timer:ReturnType<typeof setTimeout>|null=null;
  private running:Promise<void>|null=null;
  private pending:(()=>Promise<void>)|null=null;
  private lastError:Error|null=null;
  constructor(private onState:(s:SaveState)=>void){}
  schedule(job:()=>Promise<void>,immediate=false){
    this.pending=job;
    this.onState('unsaved');
    if(this.timer)clearTimeout(this.timer);
    this.timer=setTimeout(()=>{this.timer=null;void this.run()},immediate?0:1000);
  }
  async flush():Promise<boolean>{
    if(this.timer){clearTimeout(this.timer);this.timer=null}
    await this.run();
    return !this.lastError;
  }
  reset(){
    if(this.timer){clearTimeout(this.timer);this.timer=null}
    this.pending=null;
    this.lastError=null;
    this.onState('saved');
  }
  errorMessage():string|null{
    return this.lastError?this.lastError.message:null;
  }
  isConflict():boolean{
    return this.lastError!==null&&isConflictError(this.lastError);
  }
  private async run():Promise<void>{
    if(this.running){const r=this.running;await r;return this.run()}
    const job=this.pending;
    if(!job)return;
    this.pending=null;
    this.onState('saving');
    this.running=(async()=>{
      try{await job();this.lastError=null}
      catch(e){
        this.lastError=e instanceof Error?e:new Error(String(e));
        if(!this.pending)this.pending=job;
      }
    })();
    await this.running;
    this.running=null;
    if(this.lastError){this.onState(isConflictError(this.lastError)?'conflict':'failed');return}
    if(this.pending)return this.run();
    this.onState('saved');
  }
}
export function move<T>(arr:T[],from:number,to:number){const next=arr.slice();const [x]=next.splice(from,1);next.splice(to,0,x);return next}
