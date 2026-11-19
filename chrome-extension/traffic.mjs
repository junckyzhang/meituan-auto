export const TRAFFIC_COUNTS=['poi_view_uv','poi_enter_uv','poi_ord_uv'];
const RATES=['poi_view_enter_rate','poi_enter_ord_rate','poi_view_ord_rate'];
const kind=value=>value===null?'null':Array.isArray(value)?'array':typeof value;
const finite=value=>typeof value==='number'&&Number.isFinite(value)&&value>=0&&value<=1e15;

// Only field names/types are retained for troubleshooting, never merchant bodies,
// URLs, account identifiers, response messages or actual business values.
export function parseTraffic(body){
  const data=body?.data,groups=Array.isArray(data)?data.filter(g=>g?.groupId==='total'):[];
  const diagnostic={part:'funnel',data_type:kind(data),total_groups:groups.length,fields:{}};
  const fail=code=>{const e=Error(code);e.stage='metrics';e.metricDiagnostic=diagnostic;throw e;};
  if(!body||![undefined,0,'0',200,'200'].includes(body.code))fail('TRAFFIC_API_REJECTED');
  if(!Array.isArray(data))fail('TRAFFIC_RESPONSE_FORMAT_INVALID');
  if(!groups.length)fail('TRAFFIC_TOTAL_MISSING');
  if(groups.length!==1)fail('TRAFFIC_TOTAL_AMBIGUOUS');
  if(!Array.isArray(groups[0].indicators))fail('TRAFFIC_RESPONSE_FORMAT_INVALID');
  const result={};
  for(const key of [...TRAFFIC_COUNTS,...RATES]){
    const matches=groups[0].indicators.filter(i=>i?.index===key),required=TRAFFIC_COUNTS.includes(key);
    diagnostic.fields[key]=!matches.length?'missing':matches.length>1?'duplicate':kind(matches[0].value);
    if(matches.length>1)fail('TRAFFIC_METRIC_AMBIGUOUS');
    let value=matches[0]?.value;
    if(value==null||typeof value==='string'&&['','-','--','—'].includes(value.trim())){
      if(required)fail('TRAFFIC_METRIC_MISSING');
      result[key]=null;continue;
    }
    if(typeof value==='string'){
      let text=value.trim();
      if(!required&&text.endsWith('%'))text=text.slice(0,-1).trim();
      if(!/^(?:\d+|\d{1,3}(?:,\d{3})+)(?:\.\d+)?$/.test(text))fail('TRAFFIC_METRIC_INVALID');
      value=Number(text.replace(/,/g,''));
    }
    if(!finite(value)||required&&!Number.isInteger(value))fail('TRAFFIC_METRIC_INVALID');
    result[key]=value;
  }
  return result;
}
