import test from "node:test";
import assert from "node:assert/strict";
import {bounded,WaitTimeout,WAIT_MS} from "../src/shared/operations.js";
test("normal result and rejection",async()=>{
 assert.equal(WAIT_MS,15000);
 assert.equal(await bounded(()=>42,20),42);
 await assert.rejects(bounded(()=>Promise.reject(new Error("network")),20),/network/);
});
test("timeout releases caller without replay",async()=>{
 let calls=0, finish;
 const pending=new Promise(resolve=>{finish=resolve});
 await assert.rejects(bounded(()=>{calls++;return pending},10),WaitTimeout);
 assert.equal(calls,1);finish("late");
 await new Promise(resolve=>setTimeout(resolve,5));assert.equal(calls,1);
});
test("late rejection is observed, not retried",async()=>{
 let reject,calls=0;
 const pending=new Promise((_,r)=>{reject=r});
 await assert.rejects(bounded(()=>{calls++;return pending},10),WaitTimeout);
 reject(new Error("late rejection"));
 await new Promise(resolve=>setTimeout(resolve,5));assert.equal(calls,1);
});
