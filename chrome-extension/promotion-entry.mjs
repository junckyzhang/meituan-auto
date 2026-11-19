import {merchant,promoPage,promoShellUrl} from './policy.mjs';

// Session storage survives service-worker restarts but never browser restarts.
// Keep credential-bearing merchant URLs out of local/sync storage and receipts.
export function promotionEntryKey(storeId,tabId){return `promotion-entry:${encodeURIComponent(storeId)}:${tabId}`;}
export function promotionEntryStore(api,storeId,tabId){
  const key=promotionEntryKey(storeId,tabId),storage=api.storage?.session;
  return {
    async load(current){
      if(!storage)return null;
      const value=(await storage.get(key))[key];
      if(!value||value.storeId!==storeId||value.tabId!==tabId||!Number.isFinite(value.at)||Date.now()-value.at>4*60*60*1000||value.at>Date.now())return null;
      if(!merchant(current)||!promoPage(value.url))return null;
      return promoShellUrl(value.url,current);
    },
    async save(url){
      if(storage&&merchant(url)&&promoPage(url))await storage.set({[key]:{storeId,tabId,url,at:Date.now()}});
    },
    async clear(){if(storage)await storage.remove(key);}
  };
}
