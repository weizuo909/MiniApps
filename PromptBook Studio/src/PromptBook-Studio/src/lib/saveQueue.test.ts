import {describe,expect,it,vi} from 'vitest';
import {SaveQueue,isConflictError,move} from './saveQueue';
describe('SaveQueue',()=>{
  it('debounces to a single run with the newest snapshot',async()=>{
    vi.useFakeTimers();
    const runs:string[]=[];
    const q=new SaveQueue(()=>{});
    q.schedule(async()=>{runs.push('old')});
    q.schedule(async()=>{runs.push('new')});
    await vi.advanceTimersByTimeAsync(1100);
    expect(runs).toEqual(['new']);
    vi.useRealTimers();
  });
  it('is single-flight and runs a newer snapshot after the in-flight save',async()=>{
    const order:string[]=[];
    const states:string[]=[];
    const q=new SaveQueue(s=>states.push(s));
    q.schedule(async()=>{order.push('s1');await new Promise(r=>setTimeout(r,30));order.push('e1')},true);
    await new Promise(r=>setTimeout(r,5));
    q.schedule(async()=>{order.push('s2')},true);
    const ok=await q.flush();
    expect(ok).toBe(true);
    expect(order).toEqual(['s1','e1','s2']);
    expect(states[states.length-1]).toBe('saved');
  });
  it('reports conflict, blocks flush and recovers after reset',async()=>{
    const states:string[]=[];
    const q=new SaveQueue(s=>states.push(s));
    q.schedule(async()=>{throw new Error('conflict: 磁盘指纹已变化')},true);
    const ok=await q.flush();
    expect(ok).toBe(false);
    expect(states).toContain('conflict');
    q.reset();
    expect(states[states.length-1]).toBe('saved');
  });
  it('classifies conflict errors',()=>{
    expect(isConflictError(new Error('conflict: fingerprint mismatch'))).toBe(true);
    expect(isConflictError(new Error('检测到外部修改'))).toBe(true);
    expect(isConflictError(new Error('io error'))).toBe(false);
  });
  it('move reorders immutably',()=>{expect(move([1,2,3],0,2)).toEqual([2,3,1])});
  it('flush persists pending work immediately and reports saved',async()=>{
    const states:string[]=[];
    const q=new SaveQueue(s=>states.push(s));
    let saved='';
    q.schedule(async()=>{saved='snapshot-1'});
    expect(await q.flush()).toBe(true);
    expect(saved).toBe('snapshot-1');
    expect(states[states.length-1]).toBe('saved');
    expect(await q.flush()).toBe(true);
    expect(states[states.length-1]).toBe('saved');
  });
  it('exposes a readable failure message and retries the same snapshot',async()=>{
    const states:string[]=[];
    const q=new SaveQueue(s=>states.push(s));
    let calls=0;
    q.schedule(async()=>{calls+=1;if(calls===1)throw new Error('ENOSPC: 磁盘空间不足，无法写入临时文件')},true);
    expect(await q.flush()).toBe(false);
    expect(states[states.length-1]).toBe('failed');
    expect(q.errorMessage()).toContain('ENOSPC');
    expect(q.errorMessage()).toContain('磁盘空间不足');
    expect(q.isConflict()).toBe(false);
    expect(await q.flush()).toBe(true);
    expect(calls).toBe(2);
    expect(q.errorMessage()).toBeNull();
    expect(states[states.length-1]).toBe('saved');
  });
  it('distinguishes external-modification conflicts from plain io failures',async()=>{
    const states:string[]=[];
    const q=new SaveQueue(s=>states.push(s));
    q.schedule(async()=>{throw new Error('conflict: 磁盘指纹已变化（检测到外部修改）')},true);
    expect(await q.flush()).toBe(false);
    expect(q.isConflict()).toBe(true);
    expect(q.errorMessage()).toContain('指纹');
    expect(states[states.length-1]).toBe('conflict');
    q.reset();
    expect(q.errorMessage()).toBeNull();
    expect(q.isConflict()).toBe(false);
    q.schedule(async()=>{throw new Error('EPERM: operation not permitted')},true);
    expect(await q.flush()).toBe(false);
    expect(q.isConflict()).toBe(false);
    expect(q.errorMessage()).toContain('EPERM');
    expect(states[states.length-1]).toBe('failed');
  });
});
