import type {Doc,DocRuntime,PackageProject,Project,ProjectPackage,ProjectPackageV1,Round,RoundRuntime,TiptapNode,Variable} from '../types';
import {emptyRuntime} from '../types';
import {normalizeProjectIcon} from './presentation';
export const VAR_RE=/\{\{\s*([^{}]+?)\s*\}\}/g;
export const normVar=(s:string):string=>s.replace(/\s+/g,' ').trim();
export function textOf(n:TiptapNode):string{
  let out='';
  const walk=(x:TiptapNode)=>{if(typeof x.text==='string')out+=x.text;if(x.content)for(const c of x.content)walk(c);if(['paragraph','heading','blockquote','codeBlock','listItem'].includes(x.type))out+='\n'};
  walk(n);return out.replace(/\n{3,}/g,'\n\n').trim();
}
export function placeholders(root:TiptapNode):string[]{
  const found:string[]=[];const seen=new Set<string>();
  const scan=(s:string)=>{VAR_RE.lastIndex=0;let m:RegExpExecArray|null;while((m=VAR_RE.exec(s))){const name=normVar(m[1]);if(name&&!seen.has(name)){seen.add(name);found.push(name)}}};
  const walk=(x:TiptapNode)=>{if(typeof x.text==='string')scan(x.text);if(x.content)for(const c of x.content)walk(c)};
  walk(root);return found;
}
export function collectVariables(doc:Doc):Variable[]{
  const used=new Set<string>();for(const r of doc.rounds)for(const n of placeholders(r.content))used.add(n);
  const byName=new Map<string,Variable>();
  for(const v of doc.variables){const name=normVar(v.name);if(v.origin==='manual'&&name&&!byName.has(name))byName.set(name,{id:v.id,name,origin:'manual'})}
  for(const name of used){if(!byName.has(name)){const old=doc.variables.find(v=>normVar(v.name)===name);byName.set(name,old?{id:old.id,name,origin:old.origin}:{id:crypto.randomUUID(),name,origin:'auto'})}}
  return [...byName.values()].sort((a,b)=>a.name.localeCompare(b.name,'zh-Hans-CN'));
}
export function listedVariables(doc:Doc):Variable[]{
  const byName=new Map<string,Variable>();
  for(const v of doc.variables){const name=normVar(v.name);if(name&&!byName.has(name))byName.set(name,{id:v.id,name,origin:v.origin})}
  return [...byName.values()].sort((a,b)=>a.name.localeCompare(b.name,'zh-Hans-CN'));
}
export function currentRoundVariables(doc:Doc,round:Round):Variable[]{
  const stored=new Map(listedVariables(doc).map(v=>[v.name,v]));
  return placeholders(round.content).map(name=>stored.get(name)||{id:'auto-'+name,name,origin:'auto' as const});
}
export function missingRoundVars(round:Round,values:Record<string,string>):string[]{
  return placeholders(round.content).filter(name=>(values[name]??'')==='');
}
export function replacePlaceholderText(s:string,values:Record<string,string>):string{
  return s.replace(VAR_RE,(_,raw:string)=>{const name=normVar(raw);return values[name]??''});
}
export function renderNode(n:TiptapNode,values:Record<string,string>):TiptapNode{
  const c:Partial<TiptapNode>={type:n.type};
  if(n.attrs)c.attrs=n.attrs;if(n.marks)c.marks=n.marks;
  if(typeof n.text==='string')c.text=replacePlaceholderText(n.text,values);
  if(n.content)c.content=n.content.map(x=>renderNode(x,values));
  return c as TiptapNode;
}
export function cleanupBlankLines(s:string):string{return s.replace(/[ \t]+\n/g,'\n').replace(/\n{3,}/g,'\n\n').replace(/^\n+|\n+$/g,'')}
export function renderRound(round:Round,values:Record<string,string>,cleanup:boolean):string{
  const raw=textOf(renderNode(round.content,values));return cleanup?cleanupBlankLines(raw):raw;
}
export function missingVars(doc:Doc):string[]{
  const vars=collectVariables(doc);const out:string[]=[];
  for(const v of vars){if((doc.runtime.values[v.name]??'')==='')out.push(v.name)}
  return out;
}
export function ensureRuntime(doc:Doc):DocRuntime{
  const rt=doc.runtime||emptyRuntime(doc.rounds[0]?.id||'');
  const rounds:Record<string,RoundRuntime>={};
  for(const r of doc.rounds)rounds[r.id]=rt.rounds?.[r.id]||{cleanup:false,copiedAt:'',lastOutput:''};
  const active=doc.rounds.some(r=>r.id===rt.activeRoundId)?rt.activeRoundId:(doc.rounds[0]?.id||'');
  return {values:{...(rt.values||{})},rounds,activeRoundId:active,complete:!!rt.complete&&doc.rounds.length>0};
}
export function normalizeDoc(doc:Doc,reconcileAutoVariables=true):Doc{
  const runtime=ensureRuntime(doc);const withRt={...doc,runtime};
  const variables=(reconcileAutoVariables?collectVariables(withRt):listedVariables(withRt)).map(v=>{const old=doc.variables.find(x=>normVar(x.name)===v.name);return old?{...v,id:old.id,origin:old.origin}:v});
  return {...withRt,variables};
}
export function normalizeProject(p:Project,reconcileAutoVariables=true):Project{
  const documents=p.documents.map(d=>normalizeDoc(d,reconcileAutoVariables));
  const ids=new Set(documents.map(d=>d.id));
  const projectLinks=(p.projectLinks||[]).filter(([a,b])=>ids.has(a)&&ids.has(b)&&a!==b);
  const assigned=new Set<string>();
  const projectGroups=(p.projectGroups||[]).map(g=>({...g,documentIds:g.documentIds.filter(id=>{if(!ids.has(id)||assigned.has(id))return false;assigned.add(id);return true})}));
  return {...p,documents,projectLinks,projectGroups};
}
export function linkComponents(project:Project):Map<string,string>{
  const parent=new Map<string,string>();const find=(x:string):string=>{let p=parent.get(x)||x;while(parent.get(p)&&parent.get(p)!==p)p=parent.get(p)!;let y=x;while(parent.get(y)&&parent.get(y)!==y){const n=parent.get(y)!;parent.set(y,p);y=n}return p};
  const union=(a:string,b:string)=>{parent.set(find(a),find(b))};
  for(const d of project.documents)parent.set(d.id,d.id);
  for(const [a,b] of project.projectLinks)union(a,b);
  const root=new Map<string,string>();for(const d of project.documents)root.set(d.id,find(d.id));return root;
}
export function syncLinked(project:Project,sourceDocId:string):Project{
  const comp=linkComponents(project);const root=comp.get(sourceDocId);if(!root)return project;
  const members=project.documents.filter(d=>comp.get(d.id)===root);
  const merged:Record<string,string>={};
  for(const d of members)for(const v of collectVariables(d)){const val=d.runtime.values[v.name];if(val!==undefined&&val!=='')merged[v.name]=val}
  return {...project,documents:project.documents.map(d=>{
    if(comp.get(d.id)!==root)return d;
    const values={...d.runtime.values};for(const v of collectVariables(d)){if(merged[v.name]!==undefined&&d.id!==sourceDocId)values[v.name]=merged[v.name]}
    return {...d,runtime:{...d.runtime,values}};
  })};
}
export function setValueAndSync(project:Project,docId:string,name:string,value:string):Project{
  const next={...project,documents:project.documents.map(d=>d.id===docId?{...d,runtime:{...d.runtime,values:{...d.runtime.values,[name]:value}}}:d)};
  return value===''?next:syncLinked(next,docId);
}
export function resetDocRuntime(doc:Doc):Doc{
  const first=doc.rounds[0]?.id||'';
  return {...doc,runtime:{values:{},rounds:Object.fromEntries(doc.rounds.map(r=>[r.id,{cleanup:false,copiedAt:'',lastOutput:''}])),activeRoundId:first,complete:false}};
}
export function remapRuntimeIds(rounds:Round[],rt:DocRuntime,idMap:Map<string,string>,keep:boolean):DocRuntime{
  const first=rounds[0]?.id||'';
  if(!keep)return emptyRuntime(first);
  const roundsRt:Record<string,RoundRuntime>={};
  for(const r of rounds){const old=idMap.get(r.id);roundsRt[r.id]=old&&rt.rounds[old]?{...rt.rounds[old]}:{cleanup:false,copiedAt:'',lastOutput:''}}
  const oldActive=[...idMap.entries()].find(([,o])=>o===rt.activeRoundId)?.[0];
  return {values:{...rt.values},rounds:roundsRt,activeRoundId:oldActive||first,complete:rt.complete};
}
export function cloneDocStructure(doc:Doc,keepRuntime=false):Doc{
  const idMap=new Map<string,string>();
  const rounds=doc.rounds.map(r=>{const id=crypto.randomUUID();idMap.set(id,r.id);return {...structuredClone(r),id}});
  const variables=doc.variables.map(v=>({...v,id:crypto.randomUUID(),name:normVar(v.name)}));
  const runtime=remapRuntimeIds(rounds,ensureRuntime(doc),idMap,keepRuntime);
  return {...structuredClone(doc),id:crypto.randomUUID(),title:doc.title+' 副本',rounds,variables,runtime};
}
export function duplicateEngineering(project:Project,name:string,keepRuntime:boolean):Project{
  const oldToNewDoc=new Map<string,string>();
  const documents=project.documents.map(d=>{
    const nid=crypto.randomUUID();oldToNewDoc.set(d.id,nid);
    const idMap=new Map<string,string>();const rounds=d.rounds.map(r=>{const id=crypto.randomUUID();idMap.set(id,r.id);return {...structuredClone(r),id}});
    const variables=d.variables.map(v=>({...v,id:crypto.randomUUID()}));
    const runtime=remapRuntimeIds(rounds,ensureRuntime(d),idMap,keepRuntime);
    return {...structuredClone(d),id:nid,rounds,variables,runtime};
  });
  const projectLinks=project.projectLinks.map(([a,b])=>[oldToNewDoc.get(a),oldToNewDoc.get(b)]).filter((x):x is [string,string]=>!!x[0]&&!!x[1]);
  const groupMap=new Map(project.projectGroups.map(g=>[g.id,crypto.randomUUID()]));
  const projectGroups=project.projectGroups.map(g=>({...structuredClone(g),id:groupMap.get(g.id)!,parentGroupId:g.parentGroupId?groupMap.get(g.parentGroupId)||null:null,documentIds:g.documentIds.map(id=>oldToNewDoc.get(id)).filter((id):id is string=>!!id)}));
  const now=new Date().toISOString();
  return {schemaVersion:8,projectId:crypto.randomUUID(),metadata:{...project.metadata,name,createdAt:now,updatedAt:now,revision:0},documents,projectLinks,projectGroups};
}
export function buildProjectPackage(project:Project,docIds:string[],includeRuntime:boolean):ProjectPackage{
  const picked=project.documents.filter(d=>docIds.includes(d.id));
  const ids=new Set(picked.map(d=>d.id));
  const projects:PackageProject[]=picked.map(d=>({id:d.id,title:d.title,icon:d.icon,rounds:structuredClone(d.rounds),variables:structuredClone(d.variables),...(includeRuntime?{runtime:structuredClone(d.runtime)}:{})}));
  const links=project.projectLinks.filter(([a,b])=>ids.has(a)&&ids.has(b));
  return {format:'promptbook-projects',version:2,exportedAt:new Date().toISOString(),projects,links,includeRuntime};
}
export type ImportDecision={action:'copy'|'overwrite'};
export function mergeProjectPackage(project:Project,pkg:ProjectPackage|ProjectPackageV1,decide:(name:string)=>ImportDecision):{project:Project;added:number;overwritten:number}{
  if(pkg.format!=='promptbook-projects'||(pkg.version!==1&&pkg.version!==2))throw new Error('仅支持 promptbook-projects v1/v2 项目包');
  const next=structuredClone(project);let added=0,overwritten=0;const idMap=new Map<string,string>();
  for(const pd of pkg.projects){
    const first=pd.rounds[0]?.id||'';const base:Doc={id:pd.id,title:pd.title,icon:normalizeProjectIcon(pd.icon),rounds:structuredClone(pd.rounds),variables:structuredClone(pd.variables||[]),runtime:pd.runtime?structuredClone(pd.runtime):emptyRuntime(first)};
    const same=next.documents.find(d=>d.title===pd.title);
    if(same&&decide(pd.title).action==='overwrite'){const idx=next.documents.findIndex(d=>d.id===same.id);const merged=normalizeDoc({...base,id:same.id,runtime:base.runtime||emptyRuntime(base.rounds[0]?.id||'')});next.documents[idx]=merged;idMap.set(pd.id,same.id);overwritten++}
    else {const cloned=normalizeDoc({...base,id:same?crypto.randomUUID():pd.id,title:same?pd.title+' 副本':pd.title});next.documents.push(cloned);idMap.set(pd.id,cloned.id);added++}
  }
  const existing=new Set(next.projectLinks.map(([a,b])=>a+'\0'+b));
  for(const [a,b] of pkg.links){const na=idMap.get(a),nb=idMap.get(b);if(na&&nb&&na!==nb&&!existing.has(na+'\0'+nb)&&!existing.has(nb+'\0'+na))next.projectLinks.push([na,nb])}
  return {project:normalizeProject(next),added,overwritten};
}
export function renameVariable(doc:Doc,oldName:string,newNameRaw:string):Doc{
  const newName=normVar(newNameRaw);if(!newName)throw new Error('变量名不能为空');
  if(doc.variables.some(v=>normVar(v.name)===newName&&normVar(v.name)!==oldName))throw new Error('变量名已存在');
  const replaceIn=(n:TiptapNode):TiptapNode=>{const c:Partial<TiptapNode>={type:n.type};if(n.attrs)c.attrs=n.attrs;if(n.marks)c.marks=n.marks;if(typeof n.text==='string')c.text=n.text.replace(VAR_RE,(m,raw:string)=>normVar(raw)===oldName?'{{'+newName+'}}':m);if(n.content)c.content=n.content.map(replaceIn);return c as TiptapNode};
  const values={...doc.runtime.values};if(oldName in values){values[newName]=values[oldName];if(newName!==oldName)delete values[oldName]}
  return normalizeDoc({...doc,rounds:doc.rounds.map(r=>({...r,content:replaceIn(r.content)})),variables:doc.variables.map(v=>normVar(v.name)===oldName?{...v,name:newName,origin:'manual'}:v),runtime:{...doc.runtime,values}});
}
export function deleteVariable(doc:Doc,name:string):Doc{
  const used=doc.rounds.some(r=>placeholders(r.content).includes(name));if(used)throw new Error('变量仍被轮次模板使用，不能删除');
  const values={...doc.runtime.values};delete values[name];
  return normalizeDoc({...doc,variables:doc.variables.filter(v=>normVar(v.name)!==name),runtime:{...doc.runtime,values}});
}
