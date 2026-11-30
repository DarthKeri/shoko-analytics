import unittest,copy
from shoko.garage import Tokenizer,expand_market,formula
from shoko.calculation import set_cell,cell
class MultilineFormulaTests(unittest.TestCase):
 def test_lf_after_number_preserves_operand_order(self):
  text='=MIN(\nMIN($CO2;9000000000);\nROUNDUP(MAX(100;500\n)/100; 0\n)*100\n)'
  tokens=Tokenizer(text).items
  self.assertEqual('='+''.join(t.value for t in tokens),text)
 def test_market_expansion_preserves_multiline_text_and_literal_ranges(self):
  text='=IF(COUNT(P2:BC2)=0;"P2:BC2\n";MIN(500\n;AVERAGE(P2:BC2)))'
  rows=[[],[]];set_cell(rows,1,93,formula(text))
  for i in range(40):set_cell(rows,0,15+i,'Конкурент '+str(i+1))
  expand_market(rows,{1:list(range(1000,1076))})
  result=cell(rows[1],93)['formula']
  self.assertIn('"P2:BC2\n"',result)
  self.assertIn('500\n',result)
  self.assertIn('COUNT(P2:BC2;',result)
  before=copy.deepcopy(rows);expand_market(rows,{1:list(range(1000,1076))})
  self.assertEqual(rows,before)
