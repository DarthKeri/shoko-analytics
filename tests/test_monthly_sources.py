"""Month selection uses dates, never the newest file; synthetic local inputs only."""
import tempfile
import unittest
from datetime import date
from pathlib import Path
from unittest.mock import patch
from openpyxl import load_workbook
from shoko import docx_sources
from shoko.adapters import LIVE_ID, LocalTarget
from shoko.engine import Engine
from shoko.storage import AppError, file_hash
from test_mvp import fixtures


class MonthlySourcesTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)
        self.paths = fixtures(self.root/'files')
        self.engine = Engine(self.root/'state')
        self.engine.save_settings(self.paths)

    def tearDown(self):
        self.engine.close()
        self.temp.cleanup()

    def book(self, month, year, day):
        path = self.root/'files'/f'Начисление_{month:02d}-{year%100:02d}.xlsx'
        wb = load_workbook(self.paths['drivers'])
        wb['19'].title = str(day)
        wb.save(path)
        wb.close()
        return path

    def test_status_automatically_follows_month_year_and_report_day(self):
        for processing, moment in [('2026-11-20','2026-11-19'), ('2026-11-01','2026-10-31'),
                                   ('2027-01-01','2026-12-31'), ('2027-01-02','2027-01-01'),
                                   ('2028-03-01','2028-02-29')]:
            with self.subTest(processing=processing):
                day = date.fromisoformat(moment)
                path = self.book(day.month,day.year,day.day)
                before = file_hash(path)
                self.engine.save_settings({'drivers':str(path.parent/'Начисление_10-26.xlsx')})
                with patch.object(LocalTarget, 'write') as write, patch.object(self.engine.store,'backup_file') as backup:
                    self.engine.check('drivers', processing)
                    self.engine.worker.join(15)
                    self.assertFalse(self.engine.busy())
                    result = self.engine.checks['drivers']
                    self.assertTrue(result['ok'],result['message'])
                    self.assertIn(path.name,result['message'])
                    self.assertIn(day.strftime('%d.%m.%Y'),result['message'])
                    write.assert_not_called();backup.assert_not_called()
                self.assertEqual(file_hash(path),before)
                self.assertIn('{month}-{yy}',self.engine.config()['drivers'])

    def test_missing_november_never_falls_back_to_october_or_other_year(self):
        october = self.book(10,2026,19)
        self.book(11,2027,19)
        config = dict(self.engine.config(),drivers=str(october))
        with self.assertRaisesRegex(AppError,'19.11.2026.*Начисление_11-26.xlsx'):
            docx_sources.actions(config,date(2026,11,20))

    def test_all_twelve_months_resolve_without_changing_config(self):
        config = {'drivers':str(self.root/'Начисление_10-26.xlsx')}
        for month in range(1,13):
            path=self.root/f'Начисление_{month:02d}-27.xlsx'
            path.write_bytes(b'synthetic file for path resolution')
            self.assertTrue(Path(docx_sources.monthly_path(config,date(2027,month,19),date(2027,month,20))).samefile(path))
        self.assertTrue(config['drivers'].endswith('10-26.xlsx'))

    def test_fleet_crosses_months_using_the_same_folder_mask(self):
        october = self.book(10,2026,28)
        november = self.book(11,2026,11)
        config = dict(self.engine.config(),drivers=str(october),drivers_previous='')
        seen=[]
        def read(path,*args,**kwargs):
            seen.append(Path(path).name)
            return []
        with patch('shoko.docx_sources.read_excel',side_effect=read), patch('shoko.docx_sources.fleet_day',side_effect=lambda rows,day:day):
            result, paths, detail=docx_sources.fleet(config,date(2026,11,12))
        self.assertEqual(result,[11,4,28])
        self.assertEqual(seen,[november.name,october.name])
        self.assertIn(october.name,detail)

    def test_history_override_can_use_separate_folder(self):
        archive=self.root/'archive';archive.mkdir()
        expected=archive/'Начисление_12-26.xlsx';expected.touch()
        config={'drivers':str(self.root/'Начисление_11-26.xlsx'),
                'drivers_previous':str(archive/'Начисление_09-26.xlsx')}
        self.assertTrue(Path(docx_sources.monthly_path(config,date(2026,12,31),date(2027,1,9))).samefile(expected))

    def test_generic_filename_and_explicit_templates_are_preserved(self):
        for path in ['drivers.xlsx','folder/Начисление_{month}-{yy}.xlsx','{year}/book-{month}.xlsx']:
            self.assertEqual(docx_sources.monthly_template(path),path)
        self.assertEqual(docx_sources.monthly_template('C:/folder/Начисление_11-26.xlsx'),
                         'C:/folder/Начисление_{month}-{yy}.xlsx')

    def test_malformed_mask_is_explained(self):
        with self.assertRaisesRegex(AppError,'Неверный шаблон'):
            docx_sources.monthly_path({'drivers':'Начисление_{unknown}.xlsx'},date(2026,11,19),date(2026,11,20))

    def test_november_prepare_confirm_write_and_backup_use_resolved_file(self):
        from shoko.calculation import TARGET
        path = self.book(11,2026,19)
        source_before = file_hash(path)
        target_before = file_hash(self.paths['target'])
        self.engine.save_settings({'drivers':str(path.parent/'Начисление_10-26.xlsx')})
        self.engine.prepare('', '2026-11-20', selected_operations=['actions'])
        self.engine.worker.join(15)
        self.assertEqual(self.engine.state['phase'],'preview', self.engine.state['error'])
        self.assertEqual(file_hash(self.paths['target']),target_before)
        self.assertFalse(self.engine.store.copies())
        plan=self.engine.plan
        self.engine.write(plan['id'],plan['checksum'])
        self.engine.worker.join(15)
        self.assertEqual(self.engine.state['phase'],'done', self.engine.state['error'])
        result=self.engine.public_state()['history'][0]
        manifest,_=self.engine.store.copy(result['backup'])
        self.assertEqual(file_hash(Path(manifest['path'])/'original.xlsx'),target_before)
        wb=load_workbook(self.paths['target'])
        self.assertEqual(wb[TARGET]['H2'].value,1)
        self.assertTrue(any(name.startswith('BF_') for name in wb.sheetnames))
        wb.close()
        self.assertEqual(file_hash(path),source_before)

    def test_missing_month_blocks_prepare_before_backups_and_write(self):
        october=self.book(10,2026,19)
        self.engine.save_settings({'drivers':str(october)})
        before=file_hash(self.paths['target'])
        self.engine.prepare('', '2026-11-20', selected_operations=['actions'])
        self.engine.worker.join(15)
        self.assertEqual(self.engine.state['phase'],'error')
        self.assertIn('Начисление_11-26.xlsx', self.engine.state['error'])
        self.assertIn('19.11.2026', self.engine.state['error'])
        self.assertFalse(self.engine.store.copies())
        self.assertEqual(file_hash(self.paths['target']),before)

    def test_dated_month_and_year_folders_follow_processing_date(self):
        root=self.root/'Budget'
        november=root/'2026/11-26/Начисление_11-26.xlsx';november.parent.mkdir(parents=True);november.touch()
        december=root/'2026/12-26/Начисление_12-26.xlsx';december.parent.mkdir(parents=True);december.touch()
        january=root/'2027/01-27/Начисление_01-27.xlsx';january.parent.mkdir(parents=True);january.touch()
        selected=str(root/'2026/10-26/Начисление_10-26.xlsx')
        self.assertEqual(docx_sources.monthly_template(selected),str(root/'{year}/{month}-{yy}/Начисление_{month}-{yy}.xlsx'))
        config={'drivers':selected}
        for moment,processing,expected in [(date(2026,11,19),date(2026,11,20),november),
            (date(2026,12,31),date(2027,1,1),december),(date(2027,1,1),date(2027,1,2),january)]:
            self.assertTrue(Path(docx_sources.monthly_path(config,moment,processing)).samefile(expected))
        oldmask=selected.replace('Начисление_10-26','Начисление_{month}-{yy}')
        self.assertEqual(docx_sources.monthly_template(oldmask),docx_sources.monthly_template(selected))

    def test_unified_month_check_reports_both_operations_even_if_one_fails(self):
        with patch.object(self.engine,'check_one',side_effect=[AppError('нет дневного листа'),'Состав проверен']) as reader:
            self.engine.check('monthly','2026-11-20');self.engine.worker.join(15)
        self.assertEqual([call.args[0] for call in reader.call_args_list],['drivers','fleet'])
        self.assertFalse(self.engine.checks['drivers']['ok'])
        self.assertTrue(self.engine.checks['fleet']['ok'])

    def test_original_permission_save_never_writes_or_connects(self):
        with patch.object(self.engine.google,'session') as session:
            self.engine.save_settings({'target_mode':'google','target':LIVE_ID,'test_copy_confirmed':True})
            self.assertEqual(self.engine.config()['allowed_targets'],[LIVE_ID])
            self.engine.save_settings({'test_copy_confirmed':False})
            self.assertEqual(self.engine.config()['allowed_targets'],[])
            session.assert_not_called()
        self.assertFalse(self.engine.store.copies())
