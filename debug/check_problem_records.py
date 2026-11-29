import pandas as pd

df = pd.read_excel(r'Z:\Jira_TEBET\ConsololidationsTH_v2\Before_Jira_Loading\08.ΕΝΑΕΡΙΕΣ ΚΑΛΩΔΙΑΚΕΣ ΒΛΑΒΕΣ.xlsx')
df['date_col'] = pd.to_datetime(df['Ημερομηνία ανάθεσης'], errors='coerce')

problem = df[(df['date_col'].dt.day.isin([17, 18]))]

print(f'Problem records: {len(problem)}')
print('\nSample data:')
cols = ['SR', 'Ημερομηνία ανάθεσης', 'Περιοχή', 'Διεύθυνση', 'ΣΥΝΕΡΓΕΙΟ ΕΝΑΕΡΙΩΝ']
print(problem[cols].head(10).to_string(index=False))

print('\n\nField analysis:')
print(f"Unique Περιοχή values: {problem['Περιοχή'].dropna().unique().tolist()}")
print(f"Unique Διεύθυνση values: {problem['Διεύθυνση'].dropna().unique().tolist()}")
print(f"Unique ΣΥΝΕΡΓΕΙΟ ΕΝΑΕΡΙΩΝ values: {problem['ΣΥΝΕΡΓΕΙΟ ΕΝΑΕΡΙΩΝ'].dropna().unique().tolist()}")

print(f"\n\nNon-null counts in problem records:")
print(f"  Περιοχή: {problem['Περιοχή'].notna().sum()}")
print(f"  Διεύθυνση: {problem['Διεύθυνση'].notna().sum()}")
print(f"  ΣΥΝΕΡΓΕΙΟ ΕΝΑΕΡΙΩΝ: {problem['ΣΥΝΕΡΓΕΙΟ ΕΝΑΕΡΙΩΝ'].notna().sum()}")
print(f"  Ημερομηνία ανάθεσης: {problem['Ημερομηνία ανάθεσης'].notna().sum()}")
