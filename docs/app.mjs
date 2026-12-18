import {parseReport,reportCSV,titleFor} from "./drill.mjs";

const el=id=>document.getElementById(id);
const set=(id,text)=>{el(id).textContent=text;};
const make=(tag,text)=>{
  const item=document.createElement(tag);
  item.textContent=text;
  return item;
};
const group=n=>String(n).replace(/\B(?=(\d{3})+(?!\d))/g," ");
const kb=bytes=>(bytes/1024).toLocaleString("ru-RU")+" КиБ";
const chosen=(item,value)=>item.setAttribute("aria-pressed",String(value));

function display(raw) {
  const {runs,best,count}=parseReport(raw);
  const selected=new URLSearchParams(location.search).get("copy");
  const tag=run=>run.time.replace(":","");
  let current=runs.find(run=>tag(run)===selected) || runs.at(-1);
  let link;
  for(const item of runs) {
    const button=document.createElement("button");
    button.type="button";
    button.dataset.state=item.failure?"lost":"good";
    button.append(make("strong",item.time),make("span",item.failure?"Обрыв загрузки":"Проверена"));
    button.onclick=()=>openRun(item);
    el("timeline").append(button);
  }

  function table(showAll=false) {
    const rows=current.rows;
    const differences=rows.filter(row=>row.changed);
    set("diff","Расхождения · "+differences.length);
    set("all","Все заказы · "+count);
    chosen(el("diff"),!showAll);
    chosen(el("all"),showAll);
    set("then","В копии за "+current.time);
    const body=document.querySelector("tbody");
    body.replaceChildren();
    for(const {id,before,after,reason,changed} of showAll?rows:differences) {
      const row=document.createElement("tr");
      row.dataset.changed=String(changed);
      const values=[id,titleFor(before?.status),titleFor(after?.status),group(after?.rub??before.rub),reason];
      for(const [i,t] of values.entries()) {
        const td=make("td",t);
        td.dataset.label=["Заказ","В копии","В журнале","Сумма, ₽","Проверка"][i];
        row.append(td);
      }
      body.append(row);
    }
    const active=rows.filter(r=>r.before && r.before.status!=="cancelled").reduce((n,r)=>n+r.before.rub,0);
    set("audit-note","В копии "+current.count+" из "+count+" заказов. Сумма без отменённых — "+group(active)+" ₽.");
  }

  function openRun(run, save=true) {
    current=run;
    const failed=Boolean(run.failure);
    if(save) history.replaceState(null,"",location.pathname+"?copy="+tag(run));
    [...el("timeline").children].forEach((b,i)=>chosen(b,runs[i]===run));
    el("check").dataset.state=failed?"lost":"good";
    set("fileName","SQLite  /  копия за "+run.time);
    set("outcome",failed?"Восстановление остановлено":"Копия восстановлена");
    set("reason",failed?"Получено "+kb(run.bytes)+" из "+kb(run.expected)+". Файл отклонён до открытия базы.":
      "Данные прочитаны из отдельного файла. Исходная база осталась без изменений.");
    el("pick").hidden=run===best;
    set("pick","К копии за "+best.time+" →");
    el("stages").replaceChildren();
    const results=[["Размер файла",failed?kb(run.bytes)+" из "+kb(run.expected):kb(run.bytes)],
      ["SHA-256","Хеш совпадает"],["Целостность SQLite","Связи сохранены"],["Сверка записей",run.count+" из "+run.count]];
    for (const [i,[name,result]] of results.entries()) {
      const item=document.createElement("li");
      const state=failed?(i===0?"lost":"skip"):"good";
      item.dataset.state=state;
      item.append(make("strong",name),make("span",state==="skip"?"Пропущено":result));
      el("stages").append(item);
    }
    el("params").replaceChildren();
    for(const [k,v] of [["Ожидалось байт",group(run.expected)],["Получено байт",group(run.bytes)],
      ["Заказов в исходнике",run.count],["Ожидаемый SHA-256",run.sha256]]) {
      el("params").append(make("dt",k),make("dd",v));
    }
    el("legend").hidden=!failed;
    el("differences").hidden=failed;
    if(link) { URL.revokeObjectURL(link); link=null; }
    if (!failed) {
      table();
      link=URL.createObjectURL(new Blob([reportCSV(run.rows)],{type:"text/csv;charset=utf-8"}));
      el("save").href=link;
      el("save").download="reconciliation-"+tag(run)+".csv";
    } else {
      el("save").removeAttribute("href");
      document.querySelector("tbody").replaceChildren();
    }
  }

  el("pick").onclick=()=>{
    openRun(best);
    el("timeline").children[runs.indexOf(best)].focus({preventScroll:true});
  };
  el("all").onclick=()=>table(true);
  el("diff").onclick=()=>table(false);
  openRun(current,false);
  el("status").hidden=true;
  el("report").hidden=false;
}

try {
  const response=await fetch("./checks.json");
  if(!response.ok) throw new Error("Missing file");
  display(await response.json());
} catch {
  set("status","Не удалось проверить результаты. Обновите страницу или скачайте JSON.");
}
