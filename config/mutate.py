"""Each rule of KeptConfig.h reverted must fail kept_config_test. By hand, from the repository: python3 config/mutate.py"""
import subprocess,shutil,os,tempfile
src=open('config/KeptConfig.h').read()
M=[("a status that is not 0 is read as an answer","if (!s || s->status != Answered) return away();","if (!s) return away();"),
("only status 4 closes","s->status != Answered) return away","s->status == StoreAway) return away"),
("the last value serves while away","what_.away == WhenAway::LastProven && ",""),
("an older revision is taken","if (s->revision < seen_)","if (false)"),
("a foreign schema is taken","s->schema != what_.schema || ",""),
("bytes that do not fit are taken"," || !fits_ || !fits_(s->bytes)",""),
("a change leaves the value","if (state_ != State::Rewound) state_ = State::Unread;\n        subscribed_","subscribed_"),
("a rewound store is trusted at the next change","if (state_ != State::Rewound) state_ = State::Unread;\n","state_ = State::Unread; seen_ = 0;\n"),
("a refused write is read back","return away(), Write::Refused","return Write::ReadBack"),
("the subscription is asked once","|| nowMs - at_ >= what_.subscribeEveryMs",""),
("a refused subscription counts","r && r->status == Answered;\n        at_","true;\n        at_")]
bad = 0
for n,a,b in M:
    assert src.count(a)==1,(n,src.count(a))
    d=tempfile.mkdtemp(); open(d+'/KeptConfig.h','w').write(src.replace(a,b)); shutil.copy('config/kept_config_test.cc',d)
    subprocess.run(['g++','-std=c++20','-I',d,d+'/kept_config_test.cc','-o',d+'/t'],check=True)
    rc=subprocess.run([d+'/t'],capture_output=True,text=True); print('killed  ' if rc.returncode else 'SURVIVED',n,'|',rc.stdout.strip().split('\n')[-1][:90]); bad+=rc.returncode==0
print(len(M),'mutations,',bad,'survived')
import sys; sys.exit(bad > 0)
