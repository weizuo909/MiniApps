import {invoke,isTauri} from '@tauri-apps/api/core';

export type LayoutPreferences={
  editSidebarWidth:number;
  editSidebarHidden:boolean;
  runSplitA:number;
  runSplitB:number;
};

export const DEFAULT_LAYOUT:LayoutPreferences={editSidebarWidth:256,editSidebarHidden:false,runSplitA:.24,runSplitB:.58};
const SIDE_MIN=208,SIDE_MAX=480,RUN_EDGE_MIN=.14,RUN_MIDDLE_MIN=.2;

function finite(value:unknown,fallback:number):number{return typeof value==='number'&&Number.isFinite(value)?value:fallback}
function clamp(value:number,min:number,max:number):number{return Math.max(min,Math.min(max,value))}

export function normalizeRunSplits(a:unknown,b:unknown):[number,number]{
  const rightMax=1-RUN_EDGE_MIN;
  const nextB=clamp(finite(b,DEFAULT_LAYOUT.runSplitB),RUN_EDGE_MIN+RUN_MIDDLE_MIN,rightMax);
  const nextA=clamp(finite(a,DEFAULT_LAYOUT.runSplitA),RUN_EDGE_MIN,nextB-RUN_MIDDLE_MIN);
  return [Math.round(nextA*10_000)/10_000,Math.round(nextB*10_000)/10_000];
}

export function moveRunSplit(current:[number,number],which:1|2,value:number):[number,number]{
  return which===1?normalizeRunSplits(value,current[1]):normalizeRunSplits(current[0],value);
}

export function normalizeLayoutPreferences(value:Partial<LayoutPreferences>|null|undefined):LayoutPreferences{
  const [runSplitA,runSplitB]=normalizeRunSplits(value?.runSplitA,value?.runSplitB);
  return {
    editSidebarWidth:Math.round(clamp(finite(value?.editSidebarWidth,DEFAULT_LAYOUT.editSidebarWidth),SIDE_MIN,SIDE_MAX)),
    editSidebarHidden:typeof value?.editSidebarHidden==='boolean'?value.editSidebarHidden:DEFAULT_LAYOUT.editSidebarHidden,
    runSplitA,
    runSplitB
  };
}

export async function loadLayoutPreferences():Promise<LayoutPreferences>{
  if(!isTauri())return {...DEFAULT_LAYOUT};
  try{return normalizeLayoutPreferences(await invoke<Partial<LayoutPreferences>>('load_layout_preferences'))}
  catch{return {...DEFAULT_LAYOUT}}
}

export async function saveLayoutPreferences(value:LayoutPreferences):Promise<void>{
  if(!isTauri())return;
  await invoke('save_layout_preferences',{preferences:normalizeLayoutPreferences(value)});
}
