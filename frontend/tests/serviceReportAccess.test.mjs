import test from 'node:test';
import assert from 'node:assert/strict';
import { canOpenPath, serviceReportScope } from '../src/utils/permissions.js';
import { getNavigationMenu } from '../src/components/layout/navigationCatalog.js';

const user = (role, ...permissions) => ({id: role, role, permissions});
const route = '/services-report';

test('manager needs financial and reporting access; super admin already has it', () => {
  assert.equal(serviceReportScope(user('admin', 'patients_view', 'statistics_view')), 'mine');
  assert.equal(serviceReportScope(user('admin', 'patients_view', 'finance_view', 'statistics_view')), 'all');
  assert.equal(serviceReportScope(user('super_admin')), 'all');
});

test('clinic employee can see the report without gaining general statistics', () => {
  const clerk = user('administrator', 'patients_view');
  assert.equal(serviceReportScope(clerk), 'mine');
  assert.equal(canOpenPath(clerk, route), true);
  assert.equal(canOpenPath(clerk, '/statistics'), false);
  const menu = getNavigationMenu(clerk, 'hms');
  assert.ok(menu.find(x => x.key === 'hms-reports').subItems.find(x => x.key === 'services-report'));
});

test('non-clinic and inactive accounts do not get access', () => {
  assert.equal(canOpenPath(user('marketer', 'statistics_view', 'finance_view', 'patients_view'), route), false);
  assert.equal(canOpenPath({...user('administrator', 'patients_view'), is_active: false}, route), false);
  assert.equal(canOpenPath(user('patient', 'patients_view'), route), false);
});
