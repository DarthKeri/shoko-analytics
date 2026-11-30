import React,{useEffect,useRef,useState} from 'react';
import {Database,Archive,Settings as SettingsIcon,Terminal,ArrowLeft,ArrowRight} from 'lucide-react';
import * as api from './api.js';
import {Button,Errors,Modal,ChangesTable,Activity,Spinner,Tabs,dateText,timeText} from './components.jsx';
import Settings from './Settings.jsx';
import logo from './logo.png';
import Copies from './Copies.jsx';
import ActivityStatus from './ActivityStatus.jsx';
import Developer from './Developer.jsx';
import ActivityChart from './ActivityChart.jsx';

const today=()=>new Date().toLocaleDateString('sv-SE',{timeZone:'Europe/Moscow'});
const names={prices:'Приказ цен',drivers:'Акционные водители',fleet:'Состав и простои',target:'Целевая таблица',csv:'Выгрузка Гаража (CSV / XLSX)'};
const operations=[['csv','Загрузить выгрузку в лист „Выгрузка_Бот_Гараж“'],['garage','Обновить цены конкурентов в листе „Гараж“'],['actions','Обновить количество акционных водителей в листе „Предложение цен“'],['fleet','Обновить состав автопарка и простои в листе „Предложение цен“'],['prices','Обновить цены аренды из приказа в листе „Предложение цен“']];
const steps=['Проверка файлов и доступа','Чтение исходных данных','Проверка расчётов','Подготовка изменений'];
const writeSteps=['Проверка актуальности','Создание резервной копии','Запись изменений','Сверка результата'];
const menus=[['update','Обновление',Database],['copies','Копии',Archive],['developer','Разработчик',Terminal],['settings','Настройки',SettingsIcon]];

export default function App(){
  const [data,setData]=useState(null),[fatal,setFatal]=useState(''),[uiError,setUiError]=useState(''),[route,setRoute]=useState({page:'update',tab:'start'}),[date,setDate]=useState(today),[wizard,setWizard]=useState(false),[modal,setModal]=useState(null),[tick,setTick]=useState(0),[pending,setPending]=useState(false);
  const [previewAppearance,setPreviewAppearance]=useState(null);
  const [selectedOperations,setSelectedOperations]=useState([]);
  const [chartPreference,setChartPreference]=useState(null),[chartSaving,setChartSaving]=useState(false);
  const appearance=previewAppearance||data?.config.appearance||'classic';
  const routes=useRef([{page:'update',tab:'start'}]),routeIndex=useRef(0),initialized=useRef(false),lastPhase=useRef('idle'),mainRef=useRef(null);
  useEffect(()=>{mainRef.current?.scrollTo({top:0})},[route.page,route.tab,wizard]);
  const refresh=async()=>{const value=await api.state();setData(value);return value};
  useEffect(()=>{refresh().then(v=>{if(!initialized.current){initialized.current=true;setWizard(!v.config.initialized);setDate(v.config.last_date||today())}}).catch(e=>setFatal(e.message))},[]);
  useEffect(()=>{if(data?.config.last_date)setDate(data.config.last_date)},[data?.config.last_date]);
  useEffect(()=>{const timer=setInterval(()=>{refresh().catch(e=>setFatal(e.message));setTick(v=>v+1)},1500);return()=>clearInterval(timer)},[]);
  function navigate(page,tab=route.tab,internal=false){if(data?.state.phase==='writing'&&!internal)return;const next={page,tab};if(page===route.page&&tab===route.tab)return;routes.current=routes.current.slice(0,routeIndex.current+1);routes.current.push(next);routeIndex.current++;setRoute(next);setUiError('')}
  function traverse(delta){if(data?.state.phase==='writing')return;let index=routeIndex.current+delta;while(index>=0&&index<routes.current.length&&routes.current[index].page==='developer'&&!data?.config.developer)index+=delta;if(index>=0&&index<routes.current.length){routeIndex.current=index;setRoute(routes.current[index]);setUiError('')}}
  useEffect(()=>{if(!data)return;const phase=data.state.phase;if(phase!==lastPhase.current||(phase==='preview'&&route.page==='operations')){if(phase==='preview'&&data.state.operation==='prepare'&&data.plan)setModal({kind:'write',plan:data.plan});if(data.state.operation==='write'&&(phase==='writing'||phase==='done'))navigate('progress',route.tab,true);lastPhase.current=phase}},[data?.state.phase,data?.state.plan_id]);
  useEffect(()=>{if(data&&!data.config.developer&&route.page==='developer')navigate('settings')},[data?.config.developer]);
  async function call(action,values={}){setPending(true);setUiError('');try{const result=await api.action(action,values);await refresh();return result}catch(e){setUiError(e.message);return null}finally{setPending(false)}}
  if(fatal)return <div id="shoko-dark" data-appearance={appearance}><main><h2>Не удалось подключиться к приложению</h2><Errors text={fatal}/><Button onClick={()=>location.reload()}>Повторить подключение</Button></main></div>;
  if(!data)return <div id="shoko-dark" data-appearance={appearance}><main><Activity label="Загрузка приложения…"/></main></div>;
  const phase=data.state.phase,busy=pending||['preparing','writing','checking','connecting'].includes(phase),writing=phase==='writing';
  const checkResult=key=>{const result=data.checks[key];return result?.date!==date?null:result};
  const checkErrors=Object.keys(data.checks).map(checkResult).filter(c=>c&&!c.ok).map(c=>c.message).join('\n');
  const problems=uiError||(data.state.operation==='check'?checkErrors:data.state.error||checkErrors)||'';
  const elapsed=data.state.started?Math.max(0,Math.floor((Date.now()-new Date(data.state.started).getTime())/1000)):0;
  async function prepare(){await call('prepare',{date,selected_operations:selectedOperations})}
  function toggleOperation(id,checked){setSelectedOperations(items=>checked?[...items,id]:items.filter(item=>item!==id))}
  async function changeChartType(value){setChartPreference(value);setChartSaving(true);try{await api.action('chart-type',{value});await refresh()}catch(error){setUiError(error.message)}finally{setChartPreference(null);setChartSaving(false)}}
  async function openCopy(id){const result=await call('copy',{id});if(result)setModal({kind:'copy',...result})}
  const progress=(items)=> <div className="progress-list">{items.map((title,i)=><div className="sd-step" key={title}><span>{title}</span><span>{data.state.step>i?'✓ Готово':data.state.step===i?<><Spinner/> Выполняется</>:'Ожидает'}</span></div>)}</div>;
  const navigation=<div className="sd-route-controls" aria-label="История переходов"><button className="sd-route-button" aria-label="Назад" disabled={writing||routeIndex.current===0} onClick={()=>traverse(-1)}><ArrowLeft aria-hidden="true"/></button><button className="sd-route-button" aria-label="Вперёд" disabled={writing||routeIndex.current===routes.current.length-1} onClick={()=>traverse(1)}><ArrowRight aria-hidden="true"/></button></div>;
  return <div id="shoko-dark" data-appearance={appearance}><div className="sd-shell"><aside aria-label="Навигация"><div className="sd-brand"><span className="sd-logo-frame"><img className="sd-logo" src={logo} alt="Taxi Shokolad"/></span><span>Shoko<span className="sd-brand-sub">Analytics</span></span></div>{menus.filter(([key])=>key!=='developer'||data.config.developer).map(([key,label,Icon])=><button key={key} className={'sd-nav'+(key==='settings'?' sd-settings-nav':'')} aria-current={(route.page===key||(['operations','progress'].includes(route.page)&&key==='update'))?'page':undefined} disabled={writing} onClick={()=>{setWizard(false);navigate(key)}}><Icon aria-hidden="true"/>{label}</button>)}</aside><main ref={mainRef} aria-busy={busy}>{navigation}<ActivityStatus state={data.state} pending={pending} elapsed={elapsed} onCancelGoogle={()=>call('cancel-google')}/>
    {wizard?<Settings key="wizard" onPreviewAppearance={setPreviewAppearance} data={data} refresh={refresh} wizard onFinish={saved=>{setDate(saved.config.last_date||today());setWizard(false);navigate('update')}}/>:<>
      {route.page==='update'&&<section className="sd-page update-page" data-screen="update"><div className="sd-head"><h2>Обновление данных</h2></div>
        <Tabs label="Разделы обновления" value={route.tab} onChange={tab=>navigate('update',tab)} disabled={writing} items={[{id:'start',label:'Запуск'},{id:'sources',label:'Источники'}]}/>
        <div className="update-errors"><Errors text={problems}/></div>
        {route.tab==='start'?<>
          <ActivityChart activity={data.activity} type={chartPreference||data.config.chart_type||'line'} onTypeChange={changeChartType} saving={chartSaving}/>
          <div className="launch-panel"><label>Дата обработки<input type="date" value={date} onChange={e=>setDate(e.target.value)} disabled={busy}/></label>
            <div className="sd-actions launch-actions"><Button disabled={busy} onClick={()=>call('check',{date})}>Проверить статус</Button>{phase==='preparing'?<Button onClick={()=>setModal({kind:'cancel'})}>Отменить подготовку</Button>:<Button primary data-action="prepare" disabled={busy} onClick={()=>navigate('operations')}>Обновление</Button>}</div>
          </div>
          {phase==='preparing'&&<div className="launch-progress">{progress(steps)}</div>}
        </>:<>
          <div className="sources-head"><span>Дата обработки: {dateText(date)}</span><Button disabled={busy} onClick={()=>navigate('settings')}>Открыть настройки</Button></div>
          <div className="update-sources">{[...Object.keys(names),...(data.config.target_mode==='google'?['backup']:[])].map(key=>{
            const result=checkResult(key);
            const path=key==='backup'?data.config.google_backup_folder:key==='fleet'?[data.config.drivers,data.config.drivers_previous].filter(Boolean).join(' · '):data.config[key];
            return <div className="sd-source" key={key}><div className="source-heading"><strong>{key==='backup'?'Резервная копия':names[key]}</strong><div className="sd-source-file source-full-path">{path||'Не настроено'}</div></div>
              <div className="sd-source-state" role="status"><span className="sd-mark">{result?(result.ok?'✓':'✕'):'—'}</span><span>{result?result.message:'Не проверено для выбранной даты'}</span></div>
              <div className="source-actions"><Button disabled={busy} onClick={()=>call('check',{source:key,date})}>Проверить</Button></div>
            </div>
          })}</div>
          <div className="sd-footer"><Button disabled={busy} onClick={()=>call('check',{date})}>Проверить статус</Button></div>
        </>}
      </section>}
      {route.page==='operations'&&<section className="sd-page operations-page" data-screen="operations"><h2>Что обновить</h2><p className="sd-muted">Дата обработки: {dateText(date)}</p><Errors text={problems}/><div className="operation-selection-actions"><Button disabled={busy||selectedOperations.length===operations.length} onClick={()=>setSelectedOperations(operations.map(([id])=>id))}>Выбрать всё</Button></div><div className="operation-list" role="group" aria-label="Операции обновления">{operations.map(([id,label])=><label key={id} className="operation-row"><input type="checkbox" data-operation={id} checked={selectedOperations.includes(id)} disabled={busy} onChange={event=>toggleOperation(id,event.target.checked)}/><span>{label}</span></label>)}</div><div className="sd-footer"><Button primary data-action="update-selected" disabled={busy||selectedOperations.length===0} onClick={prepare}>Обновить</Button></div>{phase==='preparing'&&<div className="launch-progress"><Button onClick={()=>setModal({kind:'cancel'})}>Отменить подготовку</Button>{progress(steps)}</div>}</section>}
      {route.page==='progress'&&<section className="sd-page"><h2>{writing?'Обновление данных':phase==='done'?'Обновление завершено':'Результат обновления'}</h2>{writing?progress(writeSteps):<>{phase==='done'?<p>✓ Записанные значения проверены. Копия сохранена.</p>:<Errors text={data.state.error||'Проверьте журнал операции во вкладке разработчика'}/>}<div className="sd-footer"><div className="sd-actions"><Button onClick={()=>navigate('update')}>Вернуться к обновлению</Button><Button onClick={()=>navigate('copies')}>Открыть копии</Button></div></div></>}</section>}
      {route.page==='copies'&&<Copies data={data} busy={busy} call={call} openCopy={openCopy} error={uiError} onError={setUiError}/>}
      {route.page==='settings'&&<Settings onPreviewAppearance={setPreviewAppearance} data={data} refresh={refresh} onRestart={()=>setWizard(true)} onReset={saved=>{setData(saved);setPreviewAppearance(null);setChartPreference(null);setSelectedOperations([]);setUiError('');setDate(today());setModal(null);lastPhase.current='idle';const next={page:'update',tab:'start'};routes.current=[next];routeIndex.current=0;setRoute(next);setWizard(true)}}/>}
      {route.page==='developer'&&data.config.developer&&<Developer data={data} busy={busy} call={call} error={uiError} onError={setUiError}/>}
    </>}
  </main></div>
    {modal?.kind==='write'&&<Modal title={modal.plan.count||modal.plan.operations?.length||modal.plan.row_moves?.length?'Обновить данные?':'Данные уже актуальны'} onClose={()=>setModal(null)} actions={<><Button disabled={busy} onClick={()=>setModal(null)}>{modal.plan.count||modal.plan.operations?.length||modal.plan.row_moves?.length?'Отмена':'Закрыть'}</Button>{(modal.plan.count>0||modal.plan.operations?.length>0||modal.plan.row_moves?.length>0)&&<Button primary disabled={busy} onClick={()=>{const {id,checksum}=modal.plan;setModal(null);call('write',{id,checksum})}}>Обновить</Button>}</>}>
      <p>Дата обработки: {dateText(modal.plan.date)}</p>
      {(modal.plan.count>0||modal.plan.operations?.length>0||modal.plan.row_moves?.length>0)?<><ul>{modal.plan.selected_operations?.map(id=><li key={id}>{operations.find(([key])=>key===id)?.[1]||id}</li>)}</ul>{modal.plan.row_moves?.length>0&&<p>Модели будут размещены внутри своих блоков: {modal.plan.row_moves.map(row=>`${row.model} ${row.year}`).join(', ')}.</p>}<p>Перед записью будут созданы резервные копии.</p>{modal.plan.google_write?.parts>1&&<p>Запись пройдёт в {modal.plan.google_write.parts} частях. При ошибке уже записанные части сохранятся; обновление остановится.</p>}</>:<p>Обновление не требуется. Резервные копии не создавались.</p>}
      {modal.plan.warnings?.length>0&&<div role="alert">{modal.plan.warnings.map((text,i)=><p key={i}>{text}</p>)}</div>}
    </Modal>}
    {modal?.kind==='cancel'&&<Modal title="Отменить подготовку?" onClose={()=>setModal(null)} actions={<><Button onClick={()=>setModal(null)}>Продолжить работу</Button><Button primary onClick={()=>{setModal(null);call('cancel')}}>Отменить подготовку</Button></>}><p>Журнал сохранится. Таблица не изменится.</p></Modal>}
    {modal?.kind==='copy'&&<Modal title="Резервная копия" onClose={()=>setModal(null)} actions={<>{modal.manifest.kind==='google-drive'?modal.manifest.cloud_id&&<Button onClick={()=>call('open-cloud-copy',{id:modal.manifest.id})}>Открыть в Google</Button>:<Button onClick={()=>api.downloadCopy(modal.manifest.id).catch(e=>setUiError(e.message))}>Скачать копию</Button>}<Button onClick={()=>call('open-folder',{id:modal.manifest.id})}>Открыть папку</Button><Button onClick={()=>setModal(null)}>Закрыть</Button></>}><p>{timeText(modal.manifest.created)}</p><p className="sd-muted modal-url">{modal.manifest.target}</p>{modal.changes?.length>0&&<ChangesTable changes={modal.changes}/>}<p className="sd-source-file">{modal.manifest.kind==='google-drive'?(modal.manifest.status==='verified'?'Полная копия и текущие комментарии проверены перед записью':modal.manifest.error||'Копирование ещё не подтверждено'):'Локальная копия проверена по контрольной сумме'}</p></Modal>}
  </div>
}
