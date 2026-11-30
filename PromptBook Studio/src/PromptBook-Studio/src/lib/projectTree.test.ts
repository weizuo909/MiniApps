import {describe,expect,it} from 'vitest';
import {emptyDoc,emptyProject,emptyRuntime} from '../types';
import {deleteProjectGroupSubtree,descendantGroupIds,duplicateProjectGroupSubtree,flattenProjectTree,groupSubtreeStats,moveTreeItem} from './projectTree';

function treeProject(){const project=emptyProject('tree');project.documents=[
  {id:'a',title:'A',icon:'📝',rounds:[{id:'ra',title:'1',content:emptyDoc()}],variables:[],runtime:emptyRuntime('ra')},
  {id:'b',title:'B',icon:'💡',rounds:[{id:'rb',title:'1',content:emptyDoc()}],variables:[],runtime:emptyRuntime('rb')},
  {id:'c',title:'C',icon:'🚀',rounds:[{id:'rc',title:'1',content:emptyDoc()}],variables:[],runtime:emptyRuntime('rc')}
];project.projectGroups=[
  {id:'g1',title:'父组',collapsed:false,parentGroupId:null,colorKey:'blue',documentIds:['a']},
  {id:'g2',title:'子组',collapsed:false,parentGroupId:'g1',colorKey:'violet',documentIds:['b']}
];project.projectLinks=[['a','b'],['b','c']];return project}

describe('project tree',()=>{
  it('flattens folders before projects and carries root colors and guide tracks',()=>{const nodes=flattenProjectTree(treeProject());expect(nodes.map(node=>node.id)).toEqual(['g1','g2','b','a','c']);expect(nodes.find(node=>node.id==='b')).toMatchObject({branchColorKey:'blue',depth:2,guideContinuations:[true]})});
  it('moves projects into nested groups and back to root',()=>{let project=moveTreeItem(treeProject(),{kind:'doc',id:'c'},{mode:'inside',kind:'group',id:'g2'});expect(project.projectGroups[1].documentIds).toEqual(['b','c']);project=moveTreeItem(project,{kind:'doc',id:'c'},{mode:'inside',kind:'root'});expect(project.projectGroups[1].documentIds).toEqual(['b']);expect(flattenProjectTree(project).at(-1)?.id).toBe('c')});
  it('moves groups across parents, assigns a root identity and refuses descendant cycles',()=>{const original=treeProject();const moved=moveTreeItem(original,{kind:'group',id:'g2'},{mode:'inside',kind:'root'});expect(moved.projectGroups.find(group=>group.id==='g2')).toMatchObject({parentGroupId:null,colorKey:'violet'});const refused=moveTreeItem(original,{kind:'group',id:'g1'},{mode:'inside',kind:'group',id:'g2'});expect(refused).toBe(original)});
  it('keeps root colors on reorder and resolves a promotion collision by least use',()=>{const original=treeProject();original.projectGroups.push({id:'g3',title:'另一根组',collapsed:false,parentGroupId:null,colorKey:'violet',documentIds:[]});const reordered=moveTreeItem(original,{kind:'group',id:'g3'},{mode:'before',kind:'group',id:'g1'});expect(reordered.projectGroups.find(group=>group.id==='g3')?.colorKey).toBe('violet');const promoted=moveTreeItem(original,{kind:'group',id:'g2'},{mode:'inside',kind:'root'});expect(promoted.projectGroups.find(group=>group.id==='g2')?.colorKey).toBe('rose')});
  it('keeps the tree unchanged when an item is dropped on itself',()=>{const original=treeProject();expect(moveTreeItem(original,{kind:'group',id:'g1'},{mode:'before',kind:'group',id:'g1'})).toBe(original);expect(moveTreeItem(original,{kind:'doc',id:'a'},{mode:'before',kind:'doc',id:'a'})).toBe(original)});
  it('duplicates the full subtree and remaps only internal links',()=>{const result=duplicateProjectGroupSubtree(treeProject(),'g1');expect(result.project.projectGroups).toHaveLength(4);expect(result.project.documents).toHaveLength(5);expect(result.project.projectLinks).toHaveLength(3);expect(result.group.title).toBe('父组 副本');expect(descendantGroupIds(result.project,result.group.id).size).toBe(2)});
  it('reports and deletes a subtree with links while preserving outside projects',()=>{const project=treeProject();expect(groupSubtreeStats(project,'g1')).toEqual({groupCount:2,documentCount:2,roundCount:2});const deleted=deleteProjectGroupSubtree(project,'g1');expect(deleted.documents.map(doc=>doc.id)).toEqual(['c']);expect(deleted.projectGroups).toEqual([]);expect(deleted.projectLinks).toEqual([])});
  it('prevents deleting the only remaining project',()=>{const project=treeProject();project.documents=project.documents.slice(0,2);expect(()=>deleteProjectGroupSubtree(project,'g1')).toThrow(/至少保留/)});
});
