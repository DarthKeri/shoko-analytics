"""Synthetic Garage CSV/XLSX import, malformed reports and read-only parity."""
import copy
import csv
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
from openpyxl import Workbook
from shoko.adapters import file_hash
from shoko.bot_sources import read_garage_export
from shoko.garage import bot_offers
from shoko.storage import AppError
from shoko.validation import read_bot_source, check_bot_source
from test_garage import csv_rows, snapshot


def workbook(path, rows=None, header_row=4, title='Объявления'):
    book=Workbook();book.active.title='Анализ';book.active.append(['Do not import this sheet'])
    sheet=book.create_sheet(title)
    for _ in range(header_row-1):sheet.append(['Оформление отчёта'])
    for row in (rows if rows is not None else csv_rows()):sheet.append(row)
    book.save(path);book.close()


class GarageExcelTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory();self.folder=Path(self.tmp.name);self.path=self.folder/'moskva.xlsx'
    def tearDown(self):self.tmp.cleanup()

    def test_csv_and_xlsx_share_exact_values_and_market_results(self):
        rows=csv_rows();rows[1][2]=2019;rows[1][3]=1500
        rows[0].extend(['ID объявления','Валюта','Доп. поле'])
        rows[1].extend(['0000123','RUB',None])
        workbook(self.path,rows)
        csvpath=self.folder/'moskva.csv'
        expected=[[str(v) if v is not None else '' for v in row] for row in rows]
        with csvpath.open('w',encoding='utf-8-sig',newline='') as f:csv.writer(f,delimiter=';').writerows(expected)
        hashes=[file_hash(p) for p in (self.path,csvpath)]
        self.assertEqual(read_garage_export(self.path),expected)
        self.assertEqual(read_bot_source(self.path),read_bot_source(csvpath))
        self.assertEqual([file_hash(p) for p in (self.path,csvpath)],hashes)

    def test_numeric_year_and_decimal_price_are_valid(self):
        rows=csv_rows();rows[1][2]=2019.0;rows[1][3]=1500.5
        workbook(self.path,rows)
        self.assertEqual(bot_offers(read_bot_source(self.path))[0][1],1500.5)

    def test_only_ads_sheet_and_bounded_header_detection(self):
        for n in (1,4,20):
            with self.subTest(n=n):
                workbook(self.path,header_row=n)
                self.assertEqual(read_bot_source(self.path),csv_rows())
        workbook(self.path,header_row=21)
        with self.assertRaisesRegex(AppError,'первых 20'):read_bot_source(self.path)
        workbook(self.path,title='Когорты цен')
        with self.assertRaisesRegex(AppError,'не найден лист «Объявления»'):read_bot_source(self.path)

    def test_missing_duplicate_blank_and_multiple_headers_block(self):
        cases=[]
        rows=csv_rows();rows[0][3]='Не цена';cases.append((rows,'не найдены заголовки'))
        rows=csv_rows();rows[0].append(' Марка и модель ');rows[1].append('Volkswagen Polo');cases.append((rows,'повторяющиеся'))
        rows=csv_rows();rows[0]+=['','Хвост'];rows[1]+=['',''];cases.append((rows,'пустые'))
        rows=csv_rows();rows+=copy.deepcopy(rows);cases.append((rows,'несколько строк заголовков'))
        for rows,message in cases:
            with self.subTest(message=message):
                workbook(self.path,rows)
                with self.assertRaisesRegex(AppError,message):read_bot_source(self.path)

    def test_empty_missing_corrupt_and_wrong_extension_are_clear_errors(self):
        workbook(self.path,[csv_rows()[0]])
        with self.assertRaisesRegex(AppError,'не содержит объявлений'):read_bot_source(self.path)
        self.path.write_bytes(b'not a workbook')
        with self.assertRaisesRegex(AppError,'Не удалось прочитать'):read_bot_source(self.path)
        with self.assertRaisesRegex(AppError,'Файл не найден'):read_bot_source(self.folder/'missing.xlsx')
        wrong=self.folder/'garage.xls';wrong.write_bytes(b'not xlsx')
        with self.assertRaisesRegex(AppError,'Неверный тип'):read_bot_source(wrong)

    def test_formulas_errors_and_values_without_headers_block(self):
        for value in ('=1500+1','#DIV/0!'):
            rows=csv_rows();rows[1][3]=value;workbook(self.path,rows)
            with self.assertRaisesRegex(AppError,'D5: формула или ошибка'):read_bot_source(self.path)
        rows=csv_rows();rows[1].append('unexpected');workbook(self.path,rows)
        with self.assertRaisesRegex(AppError,'данные без заголовка'):read_bot_source(self.path)

    def test_limits_do_not_truncate_silently(self):
        workbook(self.path)
        with patch('shoko.bot_sources.MAX_CELLS',10):
            with self.assertRaisesRegex(AppError,'слишком большой'):read_bot_source(self.path)

    def test_robot_cvt_gas_and_avtoport_are_excluded_and_blank_prices_not_zero(self):
        rows=csv_rows()
        for col,value in ((5,'Робот'),(5,'Вариатор'),(4,'Пропан'),(6,'Авто-порт'),(3,None)):
            row=rows[1].copy();row[col]=value;rows.append(row)
        workbook(self.path,rows)
        data=read_bot_source(self.path)
        self.assertEqual(len(data),6) # own park removed; other rejects remain in raw import
        self.assertEqual(len(bot_offers(data)),1)

    def test_status_uses_same_reader_and_does_not_write(self):
        workbook(self.path)
        class Adapter:
            def garage_template(self):return 'Гараж 25.08.2026',snapshot()['sheets']['Гараж 25.08.2026']['values']
        before=file_hash(self.path)
        message=check_bot_source(self.path,Adapter())
        self.assertIn('XLSX, лист «Объявления»',message)
        self.assertIn('совпадений',message)
        self.assertEqual(file_hash(self.path),before)

    def test_engine_import_writes_copy_with_backup_and_repeat_csv_is_noop(self):
        from shoko.engine import Engine
        from shoko.calculation import GARAGE
        from test_mvp import fixtures
        from openpyxl import load_workbook
        paths=fixtures(self.folder/'files')
        workbook(self.path)
        paths['csv']=str(self.path)
        engine=Engine(self.folder/'workspace')
        try:
            engine.save_settings(paths)
            source_hash=file_hash(self.path);target_hash=file_hash(paths['target'])
            engine.check('csv','2026-08-20');engine.worker.join(15)
            self.assertTrue(engine.checks['csv']['ok'],engine.checks['csv']['message'])
            self.assertEqual(file_hash(paths['target']),target_hash)
            self.assertEqual(engine.store.copies(),[])
            engine.prepare('','2026-08-20',selected_operations=['csv']);engine.worker.join(15)
            self.assertEqual(engine.state['phase'],'preview',engine.state['error'])
            self.assertEqual(file_hash(paths['target']),target_hash)
            plan=engine.plan;engine.write(plan['id'],plan['checksum']);engine.worker.join(15)
            self.assertEqual(engine.state['phase'],'done',engine.state['error'])
            self.assertTrue(engine.store.copies())
            book=load_workbook(paths['target'],read_only=True,data_only=False)
            self.assertEqual(list(book[GARAGE].values)[:2],[tuple(r) for r in csv_rows()]);book.close()
            self.assertEqual(file_hash(self.path),source_hash)
            csvpath=self.folder/'same.csv'
            with csvpath.open('w',encoding='utf-8-sig',newline='') as f:csv.writer(f,delimiter=';').writerows(csv_rows())
            engine.save_settings({'csv':str(csvpath)})
            engine.prepare('','2026-08-20',selected_operations=['csv']);engine.worker.join(15)
            self.assertEqual(engine.state['phase'],'preview',engine.state['error'])
            self.assertEqual(engine.plan['changes'],[])
        finally:engine.close()
