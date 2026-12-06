import { T01StepByStepTemplate, example as example1 } from './variants/T01StepByStepTemplate';
import { T02OfficeLocationTemplate, example as example2 } from './variants/T02OfficeLocationTemplate';
import { T03OfficeDirectoryTemplate, example as example3 } from './variants/T03OfficeDirectoryTemplate';
import { T04ContactDetailsTemplate, example as example4 } from './variants/T04ContactDetailsTemplate';
import { T05OfficialWebsiteTemplate, example as example5 } from './variants/T05OfficialWebsiteTemplate';
import { T06DocumentTemplate, example as example6 } from './variants/T06DocumentTemplate';
import { T07CombinedServiceTemplate, example as example7 } from './variants/T07CombinedServiceTemplate';
import { T08FallbackStatesTemplate, example as example8 } from './variants/T08FallbackStatesTemplate';

export const chatTemplates = [
  { id: 'T01', component: T01StepByStepTemplate, example: example1 },
  { id: 'T02', component: T02OfficeLocationTemplate, example: example2 },
  { id: 'T03', component: T03OfficeDirectoryTemplate, example: example3 },
  { id: 'T04', component: T04ContactDetailsTemplate, example: example4 },
  { id: 'T05', component: T05OfficialWebsiteTemplate, example: example5 },
  { id: 'T06', component: T06DocumentTemplate, example: example6 },
  { id: 'T07', component: T07CombinedServiceTemplate, example: example7 },
  { id: 'T08', component: T08FallbackStatesTemplate, example: example8 },
] as const;

export const templateExamples = chatTemplates.map(template => template.example);
