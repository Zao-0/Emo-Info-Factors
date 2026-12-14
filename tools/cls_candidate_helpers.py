"""Candidate formatting only; never decides whether a source contains events."""
def part(name,typ='organization',role='subject'):
    return dict(mention=name,entity_type=typ,role=role)
def reject(channel,reason):
    return dict(channel_id=channel,decision='reject',reason=reason)
def emit(channel,direction,entity,reason,state='actual',quote=None,**extra):
    x=dict(channel_id=channel,decision='emit',direction=direction,entity=entity,state=state,reason=reason,**extra)
    if quote:x['quote']=quote
    return x
def measure(metric,value,unit,raw,label,value_type='level',**extra):
    return dict(metric=metric,value=value,unit=unit,raw=raw,label=label,value_type=value_type,**extra)
def event(subtype,verb,summary,quote,participants,channels,measurements=None,assertion='fact',status='reported',certainty='confirmed',stage='formal_announcement',conditions=None,**extra):
    return dict(subtype=subtype,verb=verb,summary=summary,quote=quote,participants=participants,channel_decisions=channels,measurements=measurements or [],assertion=assertion,status=status,certainty=certainty,stage=stage,conditions=conditions or [],**extra)
def annotation(raw,decision,reason,events,**extra):
    return dict(source_record_id=raw['record_id'],content_hash=raw['content_hash']['value'],whole_source_read=True,decision=decision,reason=reason,events=events,**extra)
