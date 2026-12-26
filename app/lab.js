const $ = id => document.getElementById(id);
const put = (id, text) => $(id).textContent = text;
const pretty = obj => JSON.stringify(obj,null,2);
function message(text) { put('alert',text); $('alert').hidden=false; }
function product() {
  put('product',$('client').value==='hr-portal'
    ? 'hr-read で本人の属性と社員情報を照会できます。'
    : 'profile-read で本人の属性（/me）のみ照会できます。');
}
$('client').onchange=product;
product();
$('copy').onclick=async()=>{
  try{await navigator.clipboard.writeText('Lab-pass-123');put('copy','コピー済み');}
  catch{put('copy','手動で選択');}
};
$('login').onclick=()=>location.assign('/login?client='+$('client').value+'&scope='+$('scope').checked);
const post=path=>fetch(path,{method:'POST',headers:{'x-lab':'1'}});
$('leave').onclick=async()=>{const r=await post('/leave');location.replace((await r.json()).location);};
$('path').onchange=()=>put('endpoint','/hr/'+$('path').value);
const reasons={
  OtherDepartment:'FastAPI が拒否しました。管理職も他部署の社員情報は参照できません。',
  ManagerRequired:'FastAPI が拒否しました。一般社員は本人の情報だけを参照できます。',
  DenyClient:'Apigee が拒否しました。API キーに紐づくアプリと JWT の azp が一致しません。',
  DenyScope:'Apigee が拒否しました。JWT に employee:read がありません。',
  LoginRequired:'セッションが切れました。再度ログインしてください。',
  GatewayUnavailable:'Apigee に接続できません。コンテナの状態を確認してください。'
};
$('send').onclick=async()=>{
  const path=$('path').value,mode=$('mode').value;
  $('send').disabled=true;
  put('actual','/hr/'+path);
  put('body','');put('http','…');put('reason','通信中');
  try{
    const res=await post('/call?'+new URLSearchParams({path,mode})),data=await res.json();
    const err=data.error||data.detail||'';
    put('http','HTTP '+res.status);
    $('http').className=res.ok?'':'bad';
    let reason=reasons[err];
    if(res.ok) reason='Apigee の検証を通過し、FastAPI が参照を許可しました。';
    else if(err.endsWith('InvalidApiKeyForGivenResource')) reason='Apigee が拒否しました。この API Product には対象のパスが含まれません。';
    else if(!reason && mode==='invalid') reason='Apigee が拒否しました。API キーが無効です。';
    else if(!reason && mode==='missing') reason='Apigee が拒否しました。JWT がありません。';
    put('reason',reason||'応答のエラーコードを確認してください。');put('body',pretty(data));
  }catch{put('reason','通信に失敗しました。');put('http','—');}
  finally{$('send').disabled=false;}
};
async function init(){
  if(location.hostname==='127.0.0.1'){location.replace('http://localhost:3000/');return;}
  let data;
  try {data=await (await fetch('/status')).json();}
  catch{put('status','接続を再試行中');setTimeout(init,2500);return;}
  const {ready,people,claims:c}=data;
  put('status',data.message);
  $('users').replaceChildren();
  for(const p of people){
    const row=$('users').insertRow();
    for(const v of [p.username,p.employee_id,p.department,p.job_title])row.insertCell().textContent=v;
  }
  if(!ready){if(!data.failed)setTimeout(init,2000);return;}
  $('status').className='ok';$('login').disabled=false;
  if(location.search.includes('error='))message('ログインを完了できませんでした。もう一度お試しください。');
  if(data.expired){$('leave').click();return;}
  if(!c)return;
  $('start').hidden=true;$('lab').hidden=false;
  const p=people.find(p=>p.employee_id===c.employee_id);
  put('app',c.azp+' / '+(c.azp==='hr-portal'?'hr-read':'profile-read'));
  put('who',[p?.name,c.employee_id,p?.department,c.department_code,c.job_title].join('　'));
  for(const t of people)$('path').add(new Option(t.employee_id+'　'+t.name+'　'+t.department+'・'+t.job_title,'employees/'+t.employee_id));
  $('path').onchange();
  put('tip',c.azp==='hr-portal'?'一般社員は本人のみ、課長と部長は同じ部署の社員も照会できます。':'本人照会アプリでは /me のみ許可されます。社員番号を選ぶと Apigee が拒否します。');
  put('claims',pretty(c));
  setTimeout(()=>$('leave').click(),Math.max(1000,c.exp*1000-Date.now()+1000));
  $('send').click();
}
init();
