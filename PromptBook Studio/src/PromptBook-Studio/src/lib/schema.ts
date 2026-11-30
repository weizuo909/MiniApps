import type {Doc,LegacyDoc,Project,ProjectGroup,ProjectV4,ProjectV5,ProjectV6,ProjectV7,TiptapNode} from '../types';
import {emptyRuntime} from '../types';
import {normalizeProject} from './workflow';
import {colorFromId,nextRootColor,normalizeProjectIcon} from './presentation';
const MARKS=new Set(['bold','italic','code']);
export function isTiptapNode(n:unknown,depth=0):n is TiptapNode{
  if(depth>64||!n||typeof n!=='object')return false;
  const o=n as Record<string,unknown>;
  if(typeof o.type!=='string'||!o.type)return false;
  if(o.text!==undefined&&typeof o.text!=='string')return false;
  if(o.marks!==undefined){if(!Array.isArray(o.marks))return false;for(const m of o.marks){if(!m||typeof m!=='object'||!MARKS.has((m as {type?:unknown}).type as string))return false}}
  if(o.content!==undefined){if(!Array.isArray(o.content))return false;for(const c of o.content){if(!isTiptapNode(c,depth+1))return false}}
  return true;
}
export function isTiptapDoc(n:unknown):n is TiptapNode{return isTiptapNode(n)&&(n as TiptapNode).type==='doc'&&Array.isArray((n as TiptapNode).content)}
function migrateLegacy(old:ProjectV4|ProjectV5|ProjectV6|ProjectV7):Project{
  const documents:Doc[]=old.documents.map(source=>{const d=source as LegacyDoc;const rounds=d.rounds||[];const first=rounds[0]?.id||'';return {id:d.id,title:d.title,icon:normalizeProjectIcon(d.icon),rounds,variables:Array.isArray(d.variables)?d.variables:[],runtime:d.runtime||emptyRuntime(first)}});
  let legacyGroups:Array<Omit<ProjectGroup,'colorKey'>>=[];
  if((old.schemaVersion===6||old.schemaVersion===7)&&Array.isArray(old.projectGroups))legacyGroups=old.schemaVersion===6?old.projectGroups.map(group=>({...group,parentGroupId:null})):old.projectGroups;
  const projectGroups:ProjectGroup[]=[];
  for(const group of legacyGroups)projectGroups.push({...group,colorKey:group.parentGroupId===null?nextRootColor({projectGroups}):colorFromId(group.id)});
  const draft:Project={schemaVersion:8,projectId:old.projectId||crypto.randomUUID(),metadata:old.metadata,documents,projectLinks:Array.isArray(old.projectLinks)?old.projectLinks:[],projectGroups};
  return draft;
}
export function sanitizeProject(p:Project|ProjectV4|ProjectV5|ProjectV6|ProjectV7,reconcileAutoVariables=true):Project{
  if(!p||(p.schemaVersion!==4&&p.schemaVersion!==5&&p.schemaVersion!==6&&p.schemaVersion!==7&&p.schemaVersion!==8))throw new Error('仅支持 schema v4/v5/v6/v7/v8');
  if(!p.metadata?.name||!Array.isArray(p.documents))throw new Error('工程结构无效');
  const v8:Project=p.schemaVersion===8?p:migrateLegacy(p);
  if(!Array.isArray(v8.projectLinks))throw new Error('projectLinks 必须是数组');
  if(!Array.isArray(v8.projectGroups))throw new Error('projectGroups 必须是数组');
  const ids=new Set(v8.documents.map(d=>d.id));
  for(const [a,b] of v8.projectLinks){if(!ids.has(a)||!ids.has(b)||a===b)throw new Error('projectLinks 只能连接同一工程内项目')}
  const groupIds=new Set<string>(),assigned=new Set<string>();
  for(const g of v8.projectGroups){
    if(!g.id||!g.title.trim()||typeof g.collapsed!=='boolean'||(g.parentGroupId!==null&&typeof g.parentGroupId!=='string')||!Array.isArray(g.documentIds)||!['blue','violet','rose','amber','green','cyan','orange','indigo'].includes(g.colorKey)||groupIds.has(g.id))throw new Error('项目分组结构无效');
    groupIds.add(g.id);
    for(const id of g.documentIds){if(!ids.has(id)||assigned.has(id))throw new Error('每个项目只能属于一个有效分组');assigned.add(id)}
  }
  const parents=new Map(v8.projectGroups.map(g=>[g.id,g.parentGroupId]));
  for(const g of v8.projectGroups){
    if(g.parentGroupId!==null&&!groupIds.has(g.parentGroupId))throw new Error('分组父节点不存在');
    const seen=new Set<string>([g.id]);let parent=g.parentGroupId;
    while(parent!==null){if(seen.has(parent))throw new Error('项目分组不能形成循环');seen.add(parent);parent=parents.get(parent)??null}
  }
  for(const d of v8.documents){
    if(!d.id||typeof d.title!=='string'||!Array.isArray(d.rounds))throw new Error('项目结构无效');
    d.icon=normalizeProjectIcon(d.icon);
    if(!Array.isArray(d.variables))throw new Error('variables 必须是数组');
    for(const v of d.variables){if(!v.id||typeof v.name!=='string'||(v.origin!=='auto'&&v.origin!=='manual'))throw new Error('变量结构无效')}
    if(!d.runtime||typeof d.runtime.values!=='object'||typeof d.runtime.rounds!=='object'||typeof d.runtime.activeRoundId!=='string'||typeof d.runtime.complete!=='boolean')throw new Error('runtime 结构无效');
    for(const r of d.rounds){if(!r.id||typeof r.title!=='string')throw new Error('轮次结构无效');if(!isTiptapDoc(r.content))throw new Error('轮次正文必须是 Tiptap JSON 文档，禁止 HTML 字符串')}
  }
  return normalizeProject(v8,reconcileAutoVariables);
}
export function assertNoBannedCopy(text:string){if(/90分以上顶级高分提示词合集/.test(text))throw new Error('包含禁用模块文案')}
