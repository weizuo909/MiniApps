import {DndContext,KeyboardSensor,PointerSensor,closestCenter,useSensor,useSensors} from '@dnd-kit/core';
import {SortableContext,sortableKeyboardCoordinates,useSortable,verticalListSortingStrategy,arrayMove} from '@dnd-kit/sortable';
import {CSS} from '@dnd-kit/utilities';
import {ReactNode} from 'react';
export function SortableList<T extends {id:string}>({items,onMove,render}:{items:T[];onMove:(next:T[])=>void;render:(item:T,handle:ReactNode)=>ReactNode}){
  const sensors=useSensors(useSensor(PointerSensor),useSensor(KeyboardSensor,{coordinateGetter:sortableKeyboardCoordinates}));
  return <DndContext sensors={sensors} collisionDetection={closestCenter} onDragEnd={e=>{const a=items.findIndex(i=>i.id===e.active.id);const b=items.findIndex(i=>i.id===e.over?.id);if(a>=0&&b>=0&&a!==b)onMove(arrayMove(items,a,b))}}><SortableContext items={items.map(i=>i.id)} strategy={verticalListSortingStrategy}>{items.map(i=><Row key={i.id} id={i.id}>{handle=>render(i,handle)}</Row>)}</SortableContext></DndContext>;
}
function Row({id,children}:{id:string;children:(handle:ReactNode)=>ReactNode}){
  const s=useSortable({id});
  const handle=<button className="icon" aria-label="拖动或键盘排序" title="拖动或键盘排序" {...s.attributes} {...s.listeners}>↕</button>;
  return <div ref={s.setNodeRef} style={{transform:CSS.Transform.toString(s.transform),transition:s.transition}} className="sortrow">{children(handle)}</div>;
}
