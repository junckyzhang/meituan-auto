import {SAMPLE_HEADERS,sampleRows} from './order-sample-core.mjs';

// Minimal OOXML workbook, written locally with uncompressed ZIP entries.
// Inline strings preserve long order IDs, leading zeroes and formula-like text.
const xml=value=>String(value).replace(/[\u0000-\u0008\u000b\u000c\u000e-\u001f]/g,'').replaceAll('&','&amp;').replaceAll('<','&lt;').replaceAll('>','&gt;').replaceAll('"','&quot;');
function crc32(bytes){let crc=0xffffffff;for(const b of bytes){crc^=b;for(let n=0;n<8;n++)crc=(crc>>>1)^((crc&1)?0xedb88320:0);}return (crc^0xffffffff)>>>0;}
function header(size,values){const bytes=new Uint8Array(size),v=new DataView(bytes.buffer);for(const [offset,width,value] of values)v[width===2?'setUint16':'setUint32'](offset,value,true);return bytes;}
function concat(parts){const out=new Uint8Array(parts.reduce((size,p)=>size+p.length,0));let at=0;for(const p of parts){out.set(p,at);at+=p.length;}return out;}
function zip(files){
  const encoder=new TextEncoder(),local=[],central=[];let offset=0;
  for(const [path,content] of Object.entries(files)){
    const name=encoder.encode(path),data=encoder.encode(content),crc=crc32(data),size=data.length;
    const entry=header(30,[[0,4,0x04034b50],[4,2,20],[6,2,0x800],[12,2,33],[14,4,crc],[18,4,size],[22,4,size],[26,2,name.length]]);
    local.push(entry,name,data);
    central.push(header(46,[[0,4,0x02014b50],[4,2,20],[6,2,20],[8,2,0x800],[14,2,33],[16,4,crc],[20,4,size],[24,4,size],[28,2,name.length],[42,4,offset]]),name);
    offset+=entry.length+name.length+size;
  }
  const directory=concat(central),count=Object.keys(files).length;
  return concat([...local,directory,header(22,[[0,4,0x06054b50],[8,2,count],[10,2,count],[12,4,directory.length],[16,4,offset]])]);
}
export function sampleXLSX(order){
  const rows=[SAMPLE_HEADERS,...sampleRows(order)];
  const data=rows.map((row,i)=>'<row r="'+(i+1)+'">'+row.map((value,j)=>{
    const ref=String.fromCharCode(65+j)+(i+1);
    return typeof value==='number'&&Number.isFinite(value)?'<c r="'+ref+'"><v>'+value+'</v></c>':
      '<c r="'+ref+'" t="inlineStr"><is><t xml:space="preserve">'+xml(value??'null')+'</t></is></c>';
  }).join('')+'</row>').join('');
  const spreadsheet='http://schemas.openxmlformats.org/spreadsheetml/2006/main';
  const relationships='http://schemas.openxmlformats.org/package/2006/relationships';
  return zip({
    '[Content_Types].xml':'<?xml version="1.0" encoding="UTF-8"?><Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types"><Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/><Default Extension="xml" ContentType="application/xml"/><Override PartName="/xl/workbook.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet.main+xml"/><Override PartName="/xl/worksheets/sheet1.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.worksheet+xml"/></Types>',
    '_rels/.rels':'<Relationships xmlns="'+relationships+'"><Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument" Target="xl/workbook.xml"/></Relationships>',
    'xl/workbook.xml':'<workbook xmlns="'+spreadsheet+'" xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships"><sheets><sheet name="单笔订单样例" sheetId="1" r:id="rId1"/></sheets></workbook>',
    'xl/_rels/workbook.xml.rels':'<Relationships xmlns="'+relationships+'"><Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/worksheet" Target="worksheets/sheet1.xml"/></Relationships>',
    'xl/worksheets/sheet1.xml':'<worksheet xmlns="'+spreadsheet+'"><sheetViews><sheetView workbookViewId="0"><pane ySplit="1" topLeftCell="A2" activePane="bottomLeft" state="frozen"/></sheetView></sheetViews><sheetData>'+data+'</sheetData><autoFilter ref="A1:Z'+rows.length+'"/></worksheet>',
  });
}
