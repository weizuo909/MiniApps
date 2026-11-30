import {BRANCH_COLOR_KEYS,BranchColorKey,Project} from '../types';

export const DEFAULT_PROJECT_ICON='📝';

export const EMOJI_CATEGORIES=[
  {name:'常用',items:['📝','📌','📚','📂','✅','💡','🧭','🗂️','⭐','🔔']},
  {name:'工作',items:['💼','📊','📈','🧾','🧮','⚖️','🏢','🛠️','📅','🔍']},
  {name:'创作',items:['✍️','🎨','🎬','🎵','📷','🎯','🚀','✨','🧩','🪄']},
  {name:'生活',items:['🏠','🌿','☕','🍀','❤️','🎁','🌤️','🌙','🌍','✈️']},
  {name:'状态',items:['🤔','😊','🧠','👀','🙌','⚡','🔥','🎉','💪','🌟']}
] as const;

function graphemes(value:string):string[]{
  const segmenter=typeof Intl!=='undefined'&&'Segmenter' in Intl?new Intl.Segmenter(undefined,{granularity:'grapheme'}):null;
  return segmenter?[...segmenter.segment(value)].map(part=>part.segment):[...value];
}

const EMOJI_CONTENT=/\p{Extended_Pictographic}/u;
const FLAG=/^\p{Regional_Indicator}{2}$/u;
const KEYCAP=/^[#*0-9]\uFE0F?\u20E3$/u;

export function isEmojiIcon(value:string):boolean{
  const clean=value.trim();
  if(!clean||graphemes(clean).length!==1)return false;
  return EMOJI_CONTENT.test(clean)||FLAG.test(clean)||KEYCAP.test(clean);
}

export function normalizeProjectIcon(value:unknown):string{
  return typeof value==='string'&&isEmojiIcon(value)?value.trim():DEFAULT_PROJECT_ICON;
}

export function nextRootColor(project:Pick<Project,'projectGroups'>,excludeGroupId?:string):BranchColorKey{
  const counts=new Map<BranchColorKey,number>(BRANCH_COLOR_KEYS.map(key=>[key,0]));
  for(const group of project.projectGroups)if(group.parentGroupId===null&&group.id!==excludeGroupId)counts.set(group.colorKey,(counts.get(group.colorKey)||0)+1);
  return BRANCH_COLOR_KEYS.reduce((best,key)=>(counts.get(key)||0)<(counts.get(best)||0)?key:best,BRANCH_COLOR_KEYS[0]);
}

export function colorFromId(id:string):BranchColorKey{
  let hash=2166136261;
  for(let i=0;i<id.length;i++){hash^=id.charCodeAt(i);hash=Math.imul(hash,16777619)}
  return BRANCH_COLOR_KEYS[(hash>>>0)%BRANCH_COLOR_KEYS.length];
}
