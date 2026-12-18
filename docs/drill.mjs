const states={paid:"Оплачен",shipped:"Отправлен",cancelled:"Отменён"};
export const titleFor = status => states[status] ?? "Нет записи";

function index(orders) {
  const found=new Map();
  for (const order of orders) {
    if (!/^A-\d{4}$/.test(order.id) || !Object.hasOwn(states,order.status) ||
        !Number.isSafeInteger(order.rub) || order.rub < 0 || found.has(order.id)) {
      throw new Error("Invalid order");
    }
    found.set(order.id,order);
  }
  return found;
}

export function compare(run, reference) {
  if (run.failure) throw new Error("Rejected copies cannot be reconciled");
  const saved=index(run.orders);
  const recent=index(reference);
  const ids=new Set([...recent.keys(), ...saved.keys()]);
  return Array.from(ids, id=>{
    const a=saved.get(id), b=recent.get(id);
    const reason=!a?"Новый заказ":!b?"Нет в журнале":a.rub!==b.rub?"Разные суммы":
      a.status!==b.status?"Изменён статус":"Совпадает";
    return {id,before:a,after:b,reason,changed:reason!=="Совпадает"};
  });
}

export function parseReport(raw) {
  if(raw.exercise!=="sqlite-orders-v1" || raw.runs.length!==3) throw new Error("Missing drill");
  const reference=index(raw.reference);
  const times=["08:40","09:05","09:20"];
  const runs=raw.runs.map((run,i)=>{
    const records=index(run.orders);
    if(run.time!==times[i] || !Number.isInteger(run.count) || run.count<1 ||
       !Number.isSafeInteger(run.expected) || !Number.isSafeInteger(run.bytes) ||
       run.expected<=0 || run.bytes<0 || !/^[0-9a-f]{64}$/.test(run.sha256)) throw new Error("Invalid capture");
    if (i===2) {
      if(run.failure!=="size" || run.bytes*2!==run.expected || records.size || run.count!==reference.size)
        throw new Error("Inconsistent failure");
      return run;
    }
    if(run.failure!==null || run.bytes!==run.expected || run.count!==records.size)
      throw new Error("Inconsistent restore");
    return {...run,rows:compare(run,raw.reference)};
  });
  return {runs,best:runs.findLast(r=>!r.failure),count:reference.size};
}

export function reportCSV(rows) {
  const body=[["Заказ","Статус в копии","Статус в журнале","В копии, руб.","В журнале, руб.","Результат"]];
  for(const {id,before,after,reason} of rows) {
    body.push([id,titleFor(before?.status),titleFor(after?.status),before?.rub??"",after?.rub??"",reason]);
  }
  return "\uFEFF"+body.map(r=>r.join(";")).join("\r\n")+"\r\n";
}
