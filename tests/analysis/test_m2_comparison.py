"""Analysis guards cannot turn a missing/incompatible cohort into a comparison."""
import copy,unittest
from reliops.evaluation.m2_comparison import validate_comparison,comparison_rows

class ComparisonGuards(unittest.TestCase):
 def setUp(self):
  # Synthetic metadata only: no research outcome or admission is fabricated.
  common={'schema_without_descriptions_sha256':'schema','model_settings_sha256':'settings',
          'documentation_version':None,'delivered_responses_with_verified_guide':0}
  old={'profile':'m2-six-condition-v1','candidate':'old','summary':{'episodes':12,'native_responses':20},
       'scientific_controls':{'assignment':'same','scenario':'same'},'assignment_sha256':'same','common_inputs':common}
  new=copy.deepcopy(old);new.update(profile='m2-doc-six-condition-v1',candidate='new')
  new['common_inputs'].update(documentation_version='common-tool-documentation-option-v1',delivered_responses_with_verified_guide=20)
  self.cohorts={'M2':old,'M2-DOC':new}
 def test_duplicate_historical_cohort_and_wrong_profile_rejected(self):
  validate_comparison(self.cohorts)
  bad=copy.deepcopy(self.cohorts);bad['M2-DOC']['candidate']='old'
  with self.assertRaises(ValueError):validate_comparison(bad)
  bad=copy.deepcopy(self.cohorts);bad['M2-DOC']['profile']='m2-six-condition-v1'
  with self.assertRaises(ValueError):validate_comparison(bad)
 def test_changed_target_or_tools_and_missing_delivered_guide_rejected(self):
  for section,key,value in [('scientific_controls','scenario','changed'),('common_inputs','schema_without_descriptions_sha256','changed'),('common_inputs','model_settings_sha256','changed'),('common_inputs','delivered_responses_with_verified_guide',19),('summary','episodes',11)]:
   bad=copy.deepcopy(self.cohorts);bad['M2-DOC'][section][key]=value
   with self.assertRaises(ValueError):validate_comparison(bad)

if __name__=='__main__':unittest.main()
