import assert from "node:assert/strict";
import {readFileSync} from "node:fs";
import test from "node:test";

import {compare, parseReport, reportCSV} from "../docs/drill.mjs";

const data=()=>JSON.parse(readFileSync(new URL("../docs/checks.json",import.meta.url)));

test("latest partial copy is excluded even when it has more orders",()=>{
  const report=parseReport(data());
  assert.equal(report.best.time,"09:05");
  assert.equal(report.count,7);
  assert.throws(()=>compare(report.runs.at(-1),[]),/Rejected/);
  assert.deepEqual(report.best.rows.filter(r=>r.changed).map(r=>[r.id,r.reason]),[
    ["A-1043","Изменён статус"],["A-1047","Новый заказ"]
  ]);
  assert.equal(report.runs[0].rows.filter(r=>r.changed).length,5);
});

test("CSV has a heading, seven orders and independent old and new amounts",()=>{
  const lines=reportCSV(parseReport(data()).best.rows).trim().split("\r\n");
  assert.equal(lines.length,8);
  assert.equal(lines.at(-1),"A-1047;Нет записи;Оплачен;;3200;Новый заказ");
  assert.equal(lines[2],"A-1042;Отменён;Отменён;2750;2750;Совпадает");
  assert.equal(lines[3],"A-1043;Оплачен;Отправлен;8800;8800;Изменён статус");
});

test("invalid inputs do not generate a successful restore report",()=>{
  for (const damage of [
    d=>{d.reference.push(d.reference[0]);},d=>{d.runs[0].count++;},d=>{d.runs[1].bytes--;},
    d=>{d.runs[2].failure=null;},d=>{d.runs[2].orders.push(d.reference[0]);},
    d=>{d.runs[1].sha256="wrong";},d=>{d.reference[0].id="=1+2";}
  ]) {
    const raw=data();
    damage(raw);
    assert.throws(()=>parseReport(raw));
  }
});

test("amount and disappearance differences are recorded",()=>{
  const [a,b]=data().reference;
  const rows=compare({orders:[a,b]},[{...a,rub:a.rub+1}]);
  assert.deepEqual(rows.map(row=>row.reason),["Разные суммы","Нет в журнале"]);
});
