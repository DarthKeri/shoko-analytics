import copy
import json
import tempfile
import unittest
from pathlib import Path
from datetime import date
from unittest.mock import patch

from shoko.calculation import TARGET,cell,set_cell
from shoko.garage import (bot_offers,without_own_park,own_park,competitor_columns,
                         summary_value,market_arguments,formula)
from shoko.garage_repairs import repair_garage_template,unguard
from shoko.adapters import GoogleTarget,changes_for
from shoko.validation import read_bot_source
from test_garage import snapshot,csv_rows,plan_for


class AllOffersTests(unittest.TestCase):
    def data(self,count):
        # Same-price advertisements remain distinct, no unique-price shortcut.
        data=csv_rows()
        data[1:]=[csv_rows(str(1000+n//2))[1] for n in range(count)]
        return data

    def test_all_prices_count_mean_extremes_and_preserved_formula_positions(self):
        for size in (0,1,39,40,41,74,76,201):
            with self.subTest(size=size):
                data=self.data(size)
                data+=csv_rows(model='Kia Rio',year='2021')[1:]
                plan=plan_for(rows=data);rows=plan['after']['Гараж 14.10.2026']
                cols=competitor_columns(rows)
                prices=[cell(rows[1],c) for c in cols if cell(rows[1],c)!='']
                want=[1000+n//2 for n in range(size)]
                self.assertEqual(prices,want)
                self.assertEqual(summary_value(rows,1,14,native=True),size)
                if size:
                    self.assertEqual(summary_value(rows,1,57,native=True),min(want))
                    self.assertAlmostEqual(summary_value(rows,1,59,native=True),sum(want)/size)
                    self.assertAlmostEqual(summary_value(rows,1,12,native=True),sum(want)/size)
                    self.assertEqual(summary_value(rows,1,61,native=True),max(want))
                self.assertTrue(cell(rows[1],56)['formula'].startswith('=MIN('))
                derived={(e['row'],e['col']):e['value'] for e in plan['derived']}
                self.assertEqual(derived[(2,10)],size)

    def snapshot_after(self,plan):
        result=copy.deepcopy(plan['before'])
        # Tests use same-day preparation to avoid unrelated archive names.
        for name,rows in plan['after'].items():
            raw=[[v['formula'] if isinstance(v,dict) else v for v in row] for row in rows]
            result['sheets'][name].update(raw=raw,values=copy.deepcopy(raw))
        for e in plan['derived']:
            set_cell(result['sheets'][e['sheet']]['values'],e['row']-1,e['col']-1,e['value'])
        return result

    def test_growth_shrink_repeat_preserve_user_tail_and_clear_old_prices(self):
        before=snapshot()
        set_cell(before['sheets']['Гараж 25.08.2026']['values'],0,149,'ЮКар Такси')
        set_cell(before['sheets']['Гараж 25.08.2026']['raw'],0,149,'ЮКар Такси')
        for size in (76,201,41,2,76):
            plan=plan_for(before,self.data(size),date(2026,8,25))
            rows=plan['after']['Гараж 25.08.2026'];cols=competitor_columns(rows)
            self.assertEqual(cols[40],150)
            self.assertEqual(cell(rows[0],149),'ЮКар Такси')
            self.assertEqual(sum(cell(rows[1],c)!='' for c in cols),size)
            self.assertEqual(summary_value(rows,1,14,native=True),size)
            self.assertAlmostEqual(summary_value(rows,1,59,native=True),sum(1000+n//2 for n in range(size))/size)
            self.assertEqual(cell(rows[1],58)['formula'].count('EU2:'),1)
            before=self.snapshot_after(plan)
            again=plan_for(before,self.data(size),date(2026,8,25))
            self.assertEqual(again['changes'],[])

    def test_filter_park_variants_in_calculation_and_import_without_touching_file(self):
        excluded=['Автопорт',' АВТОПОРТ\u00a0','ООО «Автопорт»','Авто-порт Москва',
                  'Авто порт','Авто\u200bпорт','AutoPort','AVTOPORT','Автопорт — аренда']
        for park in excluded:
            self.assertTrue(own_park(park),park)
        self.assertFalse(own_park('Автопортовик'))
        data=csv_rows()
        for park in excluded:
            row=csv_rows('500')[1];row[-1]=park;data.append(row)
        self.assertEqual(len(bot_offers(data)),1)
        self.assertEqual(without_own_park(data),csv_rows())
        with tempfile.TemporaryDirectory() as folder:
            path=Path(folder)/'garage.csv'
            path.write_text('\n'.join(';'.join(r) for r in data),encoding='utf-8')
            original=path.read_bytes()
            self.assertEqual(read_bot_source(path),csv_rows())
            self.assertEqual(path.read_bytes(),original)

    def test_tariff_is_unrestricted_but_other_filters_remain(self):
        rows=self.data(76)
        for col,value in ((4,'газ'),(5,'механика'),(1,'Бизнес'),(3,''),(6,'Автопорт')):
            item=csv_rows('1')[1];item[col]=value;rows.append(item)
        self.assertEqual(len(bot_offers(rows)),77)

    def test_existing_overflow_guards_remain_idempotent(self):
        before=snapshot();plan=plan_for(before,self.data(76),date(2026,8,25))
        rows=plan['after']['Гараж 25.08.2026']
        args=market_arguments(rows,2)
        core='=MIN('+args+')'
        from shoko.garage_repairs import market_guard
        guarded=market_guard(core,2)
        self.assertEqual(unguard(guarded),core)
        self.assertEqual(unguard(guarded.replace('COUNT(P2:BC2)','COUNT('+args+')')),core)

    def test_countif_uses_two_valid_ranges_and_repeats_without_duplication(self):
        before=snapshot();source=before['sheets']['Гараж 25.08.2026']
        set_cell(source['raw'],1,61,'=COUNTIF(P2:AB2;"<"&BF2)')
        plan=plan_for(before,self.data(76),date(2026,8,25))
        rows=plan['after']['Гараж 25.08.2026'];tail=market_arguments(rows,2).split(';')[1]
        expected=f'=COUNTIF(P2:BC2;"<"&BF2)+COUNTIF({tail};"<"&BF2)'
        self.assertEqual(cell(rows[1],61),formula(expected))
        again=plan_for(self.snapshot_after(plan),self.data(76),date(2026,8,25))
        self.assertEqual(again['changes'],[])

    def test_k5_2021_includes_all_tariffs(self):
        from shoko.garage import match_garage_rows
        before=snapshot();source=before['sheets']['Гараж 25.08.2026']
        source['values'][1][:3]=['Комфорт+','Kia K5',2021]
        source['raw'][1][:3]=['Комфорт+','Kia K5',2021]
        data=csv_rows(model='Kia K5',year='2021',klass='Комфорт')
        data[1:]=[data[1].copy() for _ in range(46)]
        other=csv_rows('9999',model='Kia K5',year='2021',klass='Комфорт+')[1]
        data.append(other)
        matches=match_garage_rows(source['values'],data)
        self.assertEqual(matches['prices'][1],[1500]*46+[9999])

    def test_multiline_formula_whitespace_is_stable(self):
        before=snapshot();source=before['sheets']['Гараж 25.08.2026']
        original='=IF(COUNT(P2:BC2)=0;"-"; ROUND( 1,5; \n0))'
        set_cell(source['raw'],1,102,original)
        plan=plan_for(before,self.data(76),date(2026,8,25))
        self.assertIn('; \n0)',cell(plan['after']['Гараж 25.08.2026'][1],102)['formula'])
        again=plan_for(self.snapshot_after(plan),self.data(76),date(2026,8,25))
        self.assertEqual(again['changes'],[])

    def test_formula_string_literals_are_not_rewritten(self):
        before=snapshot();source=before['sheets']['Гараж 25.08.2026']
        set_cell(source['raw'],1,102,'=";CZ2:FH2;CZ2:FH2"')
        plan=plan_for(before,self.data(76),date(2026,8,25))
        self.assertEqual(plan['after']['Гараж 25.08.2026'][1][102],formula('=";CZ2:FH2;CZ2:FH2"'))

    def test_google_payload_expands_grid_and_keeps_all_confirmed_prices(self):
        before=snapshot();before['sheets']['Гараж 25.08.2026']['cols']=103
        plan=plan_for(before,self.data(201),date(2026,8,25))
        adapter=object.__new__(GoogleTarget)
        payload=adapter.prepare_write(plan)
        from shoko.google_batches import write_batches
        requests=[r for part in write_batches(payload) for r in json.loads(part)['requests']]
        grid=[r['updateSheetProperties']['properties']['gridProperties'] for r in requests
              if 'updateSheetProperties' in r and 'gridProperties' in r['updateSheetProperties']['properties']]
        self.assertTrue(any(p['columnCount']>=264 for p in grid))
        self.assertEqual(plan['garage']['max_offers'],201)


if __name__=='__main__':unittest.main()
