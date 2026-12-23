// Bound client-side waiting; never automatically replay an operation.
export const WAIT_MS = 15000;
export class WaitTimeout extends Error {
  constructor(){super("No response after 15 seconds. The operation may still be running.");this.name="WaitTimeout";}
}
export async function bounded(operation, ms=WAIT_MS) {
  let timer;
  try {
    return await Promise.race([
      Promise.resolve().then(operation),
      new Promise((_,reject)=>{timer=setTimeout(()=>reject(new WaitTimeout()),ms)})
    ]);
  } finally {clearTimeout(timer);}
}
export function uncertain(error){return error instanceof WaitTimeout;}
