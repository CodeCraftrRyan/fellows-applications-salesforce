# Fellows Applications → Salesforce

A web app to upload PDF fellowship applications, extract key fields using regex, and update Salesforce Program Engagement (`pmdm__ProgramEngagement__c`) records.

## Setup

### 1. Install dependencies
```bash
pip install -r requirements.txt
```

### 2. Configure environment
Create a `.env` file in the project root:

```env
SF_USERNAME=your_username@org.com.sandbox
SF_PASSWORD=yourpassword
SF_SECURITY_TOKEN=yourtoken
SF_DOMAIN=test
SF_PE_OBJECT=pmdm__ProgramEngagement__c
SF_PE_NAME_FIELD=Name
```

| Variable | Description |
|---|---|
| `SF_USERNAME` | Full Salesforce username (include sandbox suffix if applicable) |
| `SF_PASSWORD` | Salesforce password |
| `SF_SECURITY_TOKEN` | [Security token](https://help.salesforce.com/s/articleView?id=sf.user_security_token.htm) |
| `SF_DOMAIN` | `test` for sandbox, omit for production |
| `SF_PE_OBJECT` | Salesforce API name of the Program Engagement object |
| `SF_PE_NAME_FIELD` | Field used to search records by name (usually `Name`) |

### 3. Run the app
```bash
python -m uvicorn main:app --reload
```

Open [http://localhost:8000](http://localhost:8000).

## Workflow

1. **Upload** a PDF fellowship application and enter the application year
2. **Review** all extracted fields (editable)
3. **Search** for the matching Salesforce Program Engagement record by name
4. **Confirm** field mapping (picklist dropdowns for relationship and hours fields)
5. **Update** the Salesforce record with one click

## Extracted Fields

| PDF Field | Salesforce Field |
|---|---|
| Email | `Email__c` |
| Cell Phone Number | `Primary_Phone__c` |
| Home Phone Number | `Secondary_Phone__c` |
| Mailing Address | `Street_Address__c` |
| City/Town | `City__c` |
| State | `State__c` |
| ZIP | `Zip_Code__c` |
| Relationship to Care Recipient | `Relation_to_CR__c` |
| Caregiver Start Year | `What_year_start_caregiving__c` |
| Hours Per Day Caregiving | `Hours_Per_Day_Caregiving__c` |
| Organizations / Volunteering | `List_Other_Volunteering__c` |
| Current Job and Employer | `Current_Job_and_Employer__c` |
| Care Recipient Name | `CR_First_Name__c` |
| CR Years of Military Service | `CR_Years_of_Service__c` |
| CR Era of Service | `CR_Era_of_Service__c` |
| CR Type of Discharge | `CR_Type_of_D__c` |
| CR Supportive of Fellowship | `CR_supportive_of_Fellowship__c` |
| CR Comfortable Sharing Details | `CR_Comfortable_Share_Details__c` |
| CR Open to Participating in Events | `CR_Open_Participating_in_Events__c` |
| CR Nature of Injury | `CR_Nature_of_Injury__c` |
| CR Disability Rating | `CR_Disability_Rating__c` |
| Letter to Senator Dole | `Letter_to_Senator__c` |

## Notes

- PDFs must have selectable text (not scanned/image-only)
- The foundation's email address is automatically excluded from the Email field
- Caregiver Start Year is calculated from the duration answer + application year entered at upload
