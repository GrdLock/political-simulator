export const FIRST = ['Alma', 'Brian', 'Carmen', 'Darnell', 'Elena', 'Franklin', 'Grace', 'Hector', 'Imani', 'Jonas', 'Keiko', 'Luther', 'Maribel', 'Nolan', 'Odessa', 'Pavel', 'Quinn', 'Rosalind', 'Samir', 'Tamsin', 'Ulises', 'Vera', 'Walter', 'Ximena', 'Yusuf', 'Zora', 'Andrea', 'Bennett', 'Camille', 'Desmond', 'Esther', 'Felix', 'Gwen', 'Hamid', 'Irene', 'Jerome', 'Katarina', 'Leonard', 'Marcus', 'Nadia', 'Owen', 'Priya', 'Raymond', 'Sofia', 'Terrence', 'Una', 'Victor', 'Wendy', 'Yolanda', 'Calvin']
export const LAST = ['Abara', 'Bellamy', 'Castellano', 'Dunmore', 'Eriksen', 'Fairbanks', 'Garrity', 'Hollis', 'Ibarra', 'Jankowski', 'Kovac', 'Lindqvist', 'Marchetti', 'Nakamura', 'Okafor', 'Prescott', 'Quintero', 'Rademacher', 'Sandoval', 'Thackeray', 'Underhill', 'Vasquez', 'Whitlock', 'Yamada', 'Zielinski', 'Ashworth', 'Brennan', 'Cardenas', 'Delacroix', 'Ellison', 'Fontaine', 'Gallagher', 'Haddad', 'Iverson', 'Jorgensen', 'Kessler', 'Larkin', 'Montoya', 'Novak', 'Ostrander', 'Pereira', 'Rinaldi', 'Sutherland', 'Tran', 'Valdez', 'Whitfield', 'Yoon', 'Zimmerman']
export const REGIONS = ['Northern Plains', 'Lakeshore', 'Capital Corridor', 'Delta Basin', 'Southern Coast', 'Highlands', 'Western Range', 'River Valley']
export const DISTRICT_WORDS = ['Harbor', 'Ridge', 'Meadow', 'Junction', 'Summit', 'Creek', 'Heights', 'Mills', 'Crossing', 'Bluff']
export const JOBS = ['nurse', 'electrician', 'teacher', 'warehouse supervisor', 'small-business owner', 'software tester', 'farmer', 'retired bus driver', 'paralegal', 'line cook', 'logistics planner', 'home health aide', 'machinist', 'graduate student', 'accountant']
export const PHILOSOPHIES = ['Textualist', 'Originalist', 'Pragmatist', 'Precedent-focused', 'Structuralist', 'Purposivist', 'Minimalist', 'Rights-focused']
export const TOPICS = ['jobs and wages', 'health costs', 'housing', 'taxes', 'public safety', 'schools', 'energy prices', 'the budget', 'civil liberties', 'small business']

export const DEBATE = {
  for: [
    'This measure addresses a problem my constituents raise at every town meeting, and the design is workable.',
    'The sponsor accepted two amendments from the committee. I am satisfied the final text is clear on scope and cost.',
    'We have waited long enough. The evidence on {topic} supports acting now with a phase-in.',
    'I will vote yes. The reporting requirements give us a way to review results after two years.',
  ],
  against: [
    'The cost estimate depends on assumptions that have not been tested. I cannot support it as written.',
    'My district would carry more of the burden than the benefit. I ask the sponsor to revisit the phase-in.',
    'There are better tools for {topic}. This bill chooses the most expensive one.',
    'I am concerned about the constitutional questions raised in committee and the likelihood of litigation.',
  ],
  mixed: [
    'I support the goal and have concerns about the timeline. I will decide after the amendment vote.',
    'Parts of this bill are sound. The enforcement section needs more work before I can commit.',
  ],
}

export const RATIONALES = [
  'District survey results were split; voted with the faction position.',
  'Pre-committee briefing changed my view on implementation cost.',
  'Voted against the faction position because of local employer feedback.',
  'Abstained pending a clearer cost estimate.',
  'Voted for after the amendment narrowed the scope.',
]

export const POST_TEMPLATES = {
  pos: [
    'Things have felt steadier lately. {topic} is the one I watch most and it is moving the right way.',
    'Our household is doing a little better than last year. Hopeful about {topic}.',
    'Went to the town hall. The discussion on {topic} was civil and I learned something.',
  ],
  neg: [
    'Another month, another bill on {topic} that does not touch what we are paying at the register.',
    'I do not see how this helps people like me. {topic} is where I need action.',
    'Hard to plan when {topic} keeps shifting. I would like to hear a concrete timeline.',
  ],
  neu: [
    'Reading the summary of the new bill on {topic}. Will wait to see how the vote goes.',
    'Mixed feelings about the latest changes to {topic}. Some parts make sense.',
    'Curious how others in my area are handling {topic}.',
  ],
}

export const CASE_QUESTIONS = [
  'Whether the statute exceeds the legislature’s authority under the general welfare clause.',
  'Whether the new requirement conflicts with an enumerated individual protection.',
  'Whether the delegation of rule-making authority is sufficiently bounded.',
  'Whether the retroactive application of the change is consistent with due process.',
]

export const HOLDINGS = [
  'A statute that falls within an enumerated power is presumed valid unless it burdens a protected right.',
  'Delegations to the executive must contain an intelligible standard that courts can review.',
  'Retroactive changes to settled obligations require a clear statement from the legislature.',
  'Measures that burden a protected right must be narrowly drawn to the stated purpose.',
]

export const HEADLINE = {
  law: (country: string, title: string) => `${country} enacts ${title}`,
  veto: (country: string, title: string) => `${country}: President vetoes ${title}`,
  struck: (country: string, name: string) => `${country}: Court strikes down law in ${name}`,
  upheld: (country: string, name: string) => `${country}: Court upholds law in ${name}`,
  shock: (name: string) => `${name} begins in all three countries`,
  shockEnd: (name: string) => `${name} ends`,
  election: (country: string, kind: string) => `${country}: ${kind} election results are in`,
  shutdown: (country: string) => `${country}: Government shutdown begins`,
  reopen: (country: string) => `${country}: Government reopens`,
  justice: (country: string, name: string) => `${country}: ${name} confirmed to the Court`,
}
