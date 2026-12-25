import assert from 'node:assert/strict';
import test from 'node:test';
import { canOpenPath } from '../src/utils/permissions.js';
import { warehouseMenuFor, getNavigationMenu, getSearchNavigation } from '../src/components/layout/navigationCatalog.js';
const admin = {role:'super_admin',permissions:[]};
const warehouseStaff={role:'admin',permissions:['warehouse_view','warehouse_edit','system_settings']};

test('marketplace is searchable and directly accessible only to the active super admin',()=>{
 assert.equal(canOpenPath(admin,'/marketplace'),true);
 assert.equal(canOpenPath(warehouseStaff,'/marketplace'),false);
 assert.equal(canOpenPath({...admin,is_active:false},'/marketplace'),false);
 assert.ok(getSearchNavigation(admin).some(x=>x.key==='marketplace'));
 assert.ok(!getSearchNavigation(warehouseStaff).some(x=>x.key==='marketplace'));
});
test('default legacy menu remains intact and preparation exposes only initial setup',()=>{
 const keys=(user,mode)=>warehouseMenuFor(user,mode).map(x=>x.key);
 assert.deepEqual(keys(admin,'legacy'),['warehouse-materials','warehouse-attention','warehouse-inventory','warehouse-deleted']);
 assert.ok(!keys(admin,'preparation').includes('warehouse-receipt'));
 assert.ok(keys(admin,'preparation').includes('warehouse-settings'));
 assert.deepEqual(keys(warehouseStaff,'preparation'),keys(warehouseStaff,'legacy'));
 assert.ok(keys(admin,'active').includes('warehouse-receipt'));
 assert.deepEqual(getNavigationMenu(admin,'warehouse','paused'),[]);
 assert.deepEqual(getNavigationMenu({role:'admin',permissions:[]},'warehouse','active'),[]);
});
