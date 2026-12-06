import { T01StepByStepTemplate } from './variants/T01StepByStepTemplate'
import { T02OfficeLocationTemplate } from './variants/T02OfficeLocationTemplate'
import { T03OfficeDirectoryTemplate } from './variants/T03OfficeDirectoryTemplate'
import { T04ContactDetailsTemplate } from './variants/T04ContactDetailsTemplate'
import { T05OfficialWebsiteTemplate } from './variants/T05OfficialWebsiteTemplate'
import { T06DocumentTemplate } from './variants/T06DocumentTemplate'
import { T07CombinedServiceTemplate } from './variants/T07CombinedServiceTemplate'
import { T08FallbackStatesTemplate } from './variants/T08FallbackStatesTemplate'

export const chatTemplates = [
  { id: 'T01', component: T01StepByStepTemplate },
  { id: 'T02', component: T02OfficeLocationTemplate },
  { id: 'T03', component: T03OfficeDirectoryTemplate },
  { id: 'T04', component: T04ContactDetailsTemplate },
  { id: 'T05', component: T05OfficialWebsiteTemplate },
  { id: 'T06', component: T06DocumentTemplate },
  { id: 'T07', component: T07CombinedServiceTemplate },
  { id: 'T08', component: T08FallbackStatesTemplate },
] as const
