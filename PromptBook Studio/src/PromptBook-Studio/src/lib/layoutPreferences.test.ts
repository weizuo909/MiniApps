import {describe,expect,it} from 'vitest';
import {DEFAULT_LAYOUT,moveRunSplit,normalizeLayoutPreferences,normalizeRunSplits} from './layoutPreferences';

describe('layout preferences',()=>{
  it('uses stable defaults for missing or invalid values',()=>{
    expect(normalizeLayoutPreferences({editSidebarWidth:Number.NaN,runSplitA:Number.POSITIVE_INFINITY})).toEqual(DEFAULT_LAYOUT);
  });

  it('clamps the project index and keeps all run panes usable',()=>{
    expect(normalizeLayoutPreferences({editSidebarWidth:999,editSidebarHidden:true,runSplitA:.01,runSplitB:.99})).toEqual({editSidebarWidth:480,editSidebarHidden:true,runSplitA:.14,runSplitB:.86});
    const [a,b]=normalizeRunSplits(.7,.3);
    expect(a).toBeGreaterThanOrEqual(.14);
    expect(b-a).toBeGreaterThanOrEqual(.2);
    expect(1-b).toBeGreaterThanOrEqual(.14);
  });

  it('moves one run separator without moving the other',()=>{
    expect(moveRunSplit([.24,.58],1,.3)).toEqual([.3,.58]);
    expect(moveRunSplit([.24,.58],2,.7)).toEqual([.24,.7]);
  });
});
