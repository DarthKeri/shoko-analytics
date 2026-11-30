import copy
import unittest
from shoko.garage import normalize_model,market_model,match_garage_rows,ignored,bot_offers
from shoko.storage import AppError
from shoko.validation import check_bot_source
from test_garage import csv_rows


# Model names are public; prices and records are entirely synthetic.
MATRIX = [
 ('Эконом','Volkswagen Polo K',2018,'эконом'),
 ('Эконом','Volkswagen Polo',2019,'эконом'),
 ('Эконом','Volkswagen Polo',2020,'эконом'),
 ('Эконом','Volkswagen Polo',2021,'эконом'),
 ('Эконом','Volkswagen Polo',2022,'эконом'),
 ('Эконом','Skoda Rapid K',2018,'эконом'),
 ('Эконом','Skoda Rapid',2021,'эконом'),
 ('Эконом','Kia Rio',2021,'эконом'),
 ('Эконом','Kia Ceed',2018,'эконом'),
 ('Эконом','Nissan Qashqai',2019,'эконом'),
 ('Эконом','Skoda Octavia К',2019,'эконом'),
 ('Эконом','Kia Ceed',2020,'эконом'),
 ('Комфорт','Geely Emgrand',2023,'комфорт'),
 ('Комфорт','Москвич 3',2023,'комфорт'),
 ('Комфорт','Skoda Octavia',2020,'эконом'),
 ('Комфорт','Kia Optima',2018,'эконом'),
 ('Комфорт','Haval Jolion',2024,'комфорт'),
 ('Комфорт','Kia Cerato',2020,'эконом'),
 ('Комфорт','Kia Cerato',2021,'комфорт'),
 ('Комфорт','Chery Tiggo 4',2022,'комфорт'),
 ('Комфорт+ (К)','Jac J7',2022,'комфорт'),
 ('Комфорт+','Geely Atlas Pro',2024,'комфорт+'),
 ('Комфорт+','Kia K5',2021,'комфорт'),
 ('Комфорт+','Kia K5 Комфорт',2022,'комфорт+'),
 ('Комфорт+ (К)','Kia Optima',2020,'комфорт'),
 ('Комфорт+','Kia Optima',2019,'комфорт'),
 ('Комфорт+','Toyota Camry',2020,'комфорт'),
 ('Комфорт+','Toyota Camry',2021,'комфорт'),
 ('Комфорт+','Faw Bestune T77',2023,'комфорт+'),
 ('Комфорт+','Haval F7',2024,'комфорт+'),
 ('Комфорт+','Hyundai Sonata',2020,'комфорт'),
 ('Комфорт+','Chery Arrizo 8',2024,'комфорт+'),
 ('Комфорт+','Chery Tiggo 7 Pro Max',2024,'комфорт+'),
 ('Комфорт+','Tenet T7',2026,'комфорт+'),
]


def template(records):
    header=['Класс','Модель','Год']+['']*12+[f'Конкурент {n}' for n in range(1,41)]
    return [header]+[list(row[:3]) for row in records]


class ModelMatrixTests(unittest.TestCase):
    def test_all_34_template_models_have_independent_matching_coverage(self):
        garage=template(MATRIX);csv=csv_rows()[:1]
        for i,(klass,model,year,source_class) in enumerate(MATRIX):
            # Market source uses the actual model, not the internal carsharing label.
            source=model.removesuffix(' K').removesuffix(' К').removesuffix(' Комфорт')
            csv+=csv_rows(str(1000+i),model=source,year=str(year),klass=source_class)[1:]
        before=copy.deepcopy((garage,csv))
        result=match_garage_rows(garage,csv)
        self.assertEqual(result['matched'],34)
        self.assertEqual(result['cleared'],0)
        self.assertEqual(result['ignored'],0)
        for i in range(34):self.assertEqual(result['prices'][i+1],[1000+i])
        self.assertEqual((garage,csv),before)

    def test_tariff_is_metadata_including_unknown_empty_and_missing_column(self):
        garage=template([('Эконом','Kia Rio',2021)])
        csv=csv_rows()[:1]
        for i,tariff in enumerate(('Эконом','Комфорт','Комфорт+','Бизнес','Экспресс','', 'Новый тариф')):
            csv+=csv_rows(str(1000+i),model='Kia Rio',year='2021',klass=tariff)[1:]
        self.assertEqual(match_garage_rows(garage,csv)['prices'][1],list(range(1000,1007)))
        without_tariff=[[v for i,v in enumerate(row) if i!=1] for row in csv]
        self.assertEqual(match_garage_rows(garage,without_tariff)['prices'][1],list(range(1000,1007)))

    def test_make_is_preserved_and_no_fuzzy_or_cross_year_matching(self):
        garage=template([('Эконом','Kia Rio',2021)])
        csv=csv_rows('1000',model='KIA  RIO',year='2021')
        for model,year in (('Toyota Rio','2021'),('Rio','2021'),('Kia Rio X','2021'),('Kia Rio','2020')):
            csv+=csv_rows('9999',model=model,year=year)[1:]
        self.assertEqual(match_garage_rows(garage,csv)['prices'][1],[1000])
        self.assertEqual(market_model('Cherry Tiggo 4'),market_model('Chery Tiggo 4'))
        self.assertNotEqual(market_model('Kia K5 Комфорт'),market_model('Kia K5 Комфорт Premium'))

    def test_diagnostics_account_for_each_excluded_offer_once(self):
        csv=csv_rows(model='Kia Rio',year='2021')
        for col,value in ((6,'Автопорт'),(4,'газ'),(5,'механика'),(3,'')):
            row=csv[1].copy();row[col]=value;csv.append(row)
        d=match_garage_rows(template([('Эконом','Kia Rio',2021)]),csv)['diagnostics'][0]
        self.assertEqual(d['raw_same_model_year'],5)
        self.assertEqual(d['matched'],1)
        self.assertEqual(d['excluded_reasons'],{'Автопорт':1,'не бензин':1,'не автомат':1,'нет цены 7/0':1})

    def test_tenet_discovery_does_not_depend_on_tariff(self):
        from shoko.model_rows import requested_models,TENET
        for tariff in ('Эконом','Бизнес',''):
            self.assertIn(TENET,requested_models({},csv_rows(model='Tenet T7',year='2026',klass=tariff)))

    def test_ceed_spelling_is_shared_but_sw_gt_and_years_are_distinct(self):
        for text in ("Kia Cee'd",'KIA CEE’D','Kia Ceeʼd','Kia Ceed'):
            self.assertEqual(normalize_model(text),'ceed')
        garage=template([('Эконом','Kia Ceed',2020),('Эконом','Kia Ceed SW',2020),('Эконом','Kia Ceed GT',2020)])
        csv=csv_rows()[:1]
        for model,price in (("Kia Cee'd",1000),('Kia Cee’d SW',2000),('Kia Cee’d GT',3000)):
            csv+=csv_rows(str(price),model=model,year='2020')[1:]
        csv+=csv_rows('999',model='Kia Ceed',year='2019')[1:]
        result=match_garage_rows(garage,csv)
        self.assertEqual(result['prices'],{1:[1000],2:[2000],3:[3000]})

    def test_legacy_model_skips_cannot_hide_valid_market(self):
        records=[('Эконом','Kia Ceed',2018),('Эконом','Kia Ceed SW',2020),('Комфорт+','FAW Bestune T77',2023)]
        csv=csv_rows()[:1]
        for klass,model,year in records:csv+=csv_rows(model=model,year=str(year),klass=klass)[1:]
        result=match_garage_rows(template(records),csv)
        self.assertEqual(result['matched'],3)
        self.assertFalse(any(ignored(key) for key in result['cars']))

    def test_different_tariffs_match_without_mutating_inputs(self):
        garage=template([('Эконом','Kia Rio',2021),('Эконом','Volkswagen Polo',2019)])
        csv=csv_rows(model='Kia Rio',year='2021',klass='Комфорт')
        csv+=csv_rows(model='Volkswagen Polo',year='2019',klass='Бизнес')[1:]
        original=copy.deepcopy((garage,csv))
        self.assertEqual(match_garage_rows(garage,csv)['matched'],2)
        self.assertEqual((garage,csv),original)
        class Adapter:
            def garage_template(self):return 'Гараж 19.10.2026',garage
        self.assertIn('тариф не ограничивает',check_bot_source('synthetic.csv',Adapter(),csv))

    def test_missing_market_status_is_clear_without_inventing_prices(self):
        garage=template([('Эконом','Kia Rio',2021),('Эконом','Nissan Qashqai',2019)])
        class Adapter:
            def garage_template(self):return 'Гараж 19.10.2026',garage
        message=check_bot_source('synthetic.csv',Adapter(),csv_rows(model='Kia Rio',year='2021'))
        self.assertIn('Без подходящих предложений: Nissan Qashqai 2019',message)


if __name__=='__main__':unittest.main()
