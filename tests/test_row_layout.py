"""Native row placement contract, independent keys, totals and preserved formula text."""
import copy,json,unittest
from shoko.row_layout import plan_layout,permutation,remap_formula,normalized_result
from shoko.calculation import TARGET,set_cell,cell
from shoko.adapters import GoogleTarget
from shoko.sheet_backups import planned_backups
from shoko.google_batches import write_batches
from shoko.storage import AppError
from shoko.garage import match_garage_rows
from test_garage import csv_rows


def layout_fixture():
    rows=[['Класс','Модель','Год'],['Эконом','Volkswagen Polo',2019],['Эконом','Volkswagen Polo K',2018],[],[],
          ['Комфорт','Toyota Camry',2021],[],['Комфорт +','Chery Tiggo 7 Pro Max',2024],['Комфорт +','Haval F7',2024],[],
          ['Цветовая легенда предложения цен'],['','Модель с акцией'],['','Предыдущее понижение'],
          ['Эконом','Volkswagen Polo K',2019],['Комфорт +','Tenet T7',2026]]
    for r,total in ((1,20),(2,30),(5,40),(7,50),(8,60),(13,63),(14,19)):
        set_cell(rows,r,15,total)
    raw=copy.deepcopy(rows)
    for row,text,total in ((3,'=SUM(P2:P3)',50),(6,'=P6',40),(9,'=SUM(P8:P9)',110),(10,'=P4+P7+P10',200)):
        set_cell(raw,row,15,text);set_cell(rows,row,15,total)
    sheet={'id':1,'rows':40,'cols':31,'values':rows,'raw':raw,'merges':[],
           'formula_cells':[[3,15],[6,15],[9,15],[10,15]]}
    return {'mode':'google','sheets':{TARGET:sheet},'metadata':{'sheets':[{'properties':{'sheetId':1,'title':TARGET,'index':0}}]}}


class LayoutTests(unittest.TestCase):
    def test_two_rows_go_inside_groups_and_existing_rows_are_not_duplicated(self):
        before=layout_fixture();original=copy.deepcopy(before)
        moves,checks=plan_layout(before,{TARGET:before['sheets'][TARGET]['values']})
        self.assertEqual(before,original)
        self.assertEqual([m['model'] for m in moves],['Volkswagen Polo K','Tenet T7'])
        order=permutation(40,moves)
        result=[before['sheets'][TARGET]['values'][i] if i<len(before['sheets'][TARGET]['values']) else [] for i in order]
        self.assertEqual(result[2][1],'Volkswagen Polo K')
        self.assertEqual(result[9][1],'Tenet T7')
        footer=next(i for i,row in enumerate(result) if cell(row,0)=='Цветовая легенда предложения цен')
        self.assertLess(9,footer)
        self.assertEqual(sum(cell(row,1)=='Tenet T7' for row in result),1)
        self.assertEqual(plan_layout(before,{TARGET:result}),([],[]))
        expected={(v['row'],v['col']):v['value'] for v in checks}
        self.assertEqual(expected[(4,16)],113)
        self.assertEqual(expected[(10,16)],129)
        self.assertEqual(expected[(11,16)],282)

    def test_formula_remapping_updates_cells_but_not_strings_other_sheets_or_let_names(self):
        mapping={61:11,22:23}
        self.assertEqual(remap_formula('=SUM(P5:P22)',TARGET,mapping),'=SUM(P5:P23)')
        self.assertEqual(remap_formula("='Предложение цен'!$G$61",'Гараж',mapping),"='Предложение цен'!$G$11")
        text="""=LET(found;ROW('Предложение цен'!G:G);IF(A1="P61";INDEX(found;1);'Другой лист'!P61))"""
        self.assertEqual(remap_formula(text,TARGET,mapping),text)
        self.assertEqual(remap_formula('=P61','Гараж',mapping),'=P61')

    def test_native_result_is_reindexed_for_verification_without_mutating_snapshot(self):
        before=layout_fixture();moves,_=plan_layout(before,{TARGET:before['sheets'][TARGET]['values']})
        order=permutation(40,moves);forward={old+1:new+1 for new,old in enumerate(order)}
        result=copy.deepcopy(before);sheet=result['sheets'][TARGET]
        for field in ('raw','values'):
            data=sheet[field];sheet[field]=[copy.deepcopy(data[i]) if i<len(data) else [] for i in order]
        for row in sheet['raw']:
            for c,value in enumerate(row):
                if isinstance(value,str) and value.startswith('='):row[c]=remap_formula(value,TARGET,forward)
        sheet['formula_cells']=[[forward[r+1]-1,c] for r,c in sheet['formula_cells']]
        original=copy.deepcopy(result)
        normal=normalized_result({'row_moves':moves,'after':{TARGET:before['sheets'][TARGET]['values']}},result)
        self.assertEqual(result,original)
        self.assertEqual(normal['sheets'][TARGET]['raw'],before['sheets'][TARGET]['raw'])
        with self.assertRaises(AppError):normalized_result({'row_moves':moves,'after':{TARGET:before['sheets'][TARGET]['values']}},before)

    def test_moves_are_last_atomic_batch_and_structural_only_plan_has_backup(self):
        before=layout_fixture();after={TARGET:before['sheets'][TARGET]['values']};moves,_=plan_layout(before,after)
        backups=planned_backups(before,[],[],structural={TARGET})
        self.assertEqual(backups[0]['source'],TARGET)
        plan={'before':before,'after':after,'changes':[],'operations':[],'row_moves':moves,'sheet_backups':backups}
        batches=write_batches(object.__new__(GoogleTarget).prepare_write(plan))
        self.assertEqual(len(batches),2)
        first=json.loads(batches[0])['requests'];last=json.loads(batches[1])['requests']
        self.assertTrue(any('duplicateSheet' in x for x in first))
        self.assertTrue(all('moveDimension' in x for x in last))
        self.assertEqual(len(last),2)

    def test_missing_class_block_blocks_before_any_native_write(self):
        before=layout_fixture();rows=copy.deepcopy(before['sheets'][TARGET]['values'])
        rows[7][0]='Комфорт';rows[8][0]='Комфорт'
        with self.assertRaisesRegex(AppError,'основной блок'):plan_layout(before,{TARGET:rows})

    def test_layout_only_plan_is_exposed_for_confirmation_when_cell_changes_are_zero(self):
        import tempfile
        from shoko.engine import Engine
        with tempfile.TemporaryDirectory() as root:
            engine=Engine(root,record_launch=False)
            try:
                move=dict(sheet=TARGET,source_row=61,destination_row=11,model='Volkswagen Polo K',year=2019)
                engine.plan=dict(id='layout-only',date='2026-10-19',url='',warnings=[],created='2026-10-26',checksum='synthetic',
                    changes=[],after={TARGET:[]},row_moves=[move])
                state=engine.public_state()
                self.assertEqual(state['plan']['count'],0)
                self.assertEqual(state['plan']['row_moves'],[move])
            finally:engine.close()

    def test_octavia_exception_is_limited_to_2020_and_the_economy_offer(self):
        header=['Класс','Модель','Год']+['']*12+[f'Конкурент {i}' for i in range(1,41)]
        matches=match_garage_rows([header,['Комфорт','Skoda Octavia',2020]],csv_rows(model='Skoda Octavia',year='2020',klass='Эконом'))
        self.assertEqual(matches['matched'],1)
