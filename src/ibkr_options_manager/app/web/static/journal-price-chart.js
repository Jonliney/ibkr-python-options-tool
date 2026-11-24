(() => {
  function initialize(root) {
    if (root.dataset.initialized) return;
    root.dataset.initialized = 'true';
    const listeners = new AbortController();
    const svg = root.querySelector('svg');
    const breakeven = svg.querySelector('[data-breakeven-gradient]');
    const points = [...svg.querySelectorAll('[data-price-point]')];
    const tooltip = root.querySelector('[data-price-tooltip]');
    const error = root.querySelector('[data-scenario-error]');
    const context = root.querySelector('[data-price-context]');
    const basis = Number(root.dataset.scenarioEntry);
    const baseLow = Number(root.dataset.scenarioLow);
    const baseSpread = Number(root.dataset.scenarioSpread);
    const money = value => new Intl.NumberFormat('en-GB', {
      style:'currency', currency:root.dataset.scenarioCurrency, currencyDisplay:'narrowSymbol'
    }).format(value);
    const bars = points.map(point => ({
      point, low:baseLow + Number(point.dataset.lowFraction)*baseSpread,
      high:baseLow + Number(point.dataset.highFraction)*baseSpread,
      close:baseLow + Number(point.dataset.yFraction)*baseSpread,
      timestamp:Number(point.dataset.timestamp), date:point.dataset.dateLabel
    }));
    const fields = Object.fromEntries(['stop','target'].map(kind =>
      [kind, root.querySelector(`[data-scenario-input="${kind}"]`)]));
    const levels = {stop:Number(fields.stop.value), target:Number(fields.target.value)};
    const committed = {...levels};
    const labels = Object.fromEntries(['stop','target'].map(kind =>
      [kind, root.querySelector(`[data-scenario-drag="${kind}"]`)]));
    let selected = -1, drag = null, scale = null, inspectionAnchor = null;
    const ns = 'http://www.w3.org/2000/svg';
    const make = (tag, attributes) => {
      const element = document.createElementNS(ns, tag);
      Object.entries(attributes).forEach(([key,value])=>element.setAttribute(key,value));
      svg.append(element); return element;
    };
    const events = make('g', {'aria-hidden':'true', class:'journal-price-events'});
    svg.insertBefore(events, svg.querySelector('[data-price-segment]'));
    const lines = {}, hits = {}, leaders = {};
    ['stop','target'].forEach(kind => {
      lines[kind] = make('line', {class:`journal-scenario-line journal-scenario-${kind}`});
      leaders[kind] = make('line', {class:`journal-scenario-line journal-scenario-${kind}`});
      hits[kind] = make('line', {'data-scenario-drag':kind, class:'journal-scenario-hit'});
    });
    const extrema = ['low','high'].map(kind => {
      const bar = bars.reduce((best,item)=>
        (kind==='low' ? item.low<best.low : item.high>best.high) ? item : best);
      const mark = make('circle', {r:4, class:'journal-price-extreme',
        tabindex:0, role:'button', 'aria-label':`${kind==='low'?'Lowest':'Highest'} observed bid ${money(bar[kind])}, ${bar.date}`});
      const difference = bar[kind] - basis;
      if (Math.abs(difference)>Number.EPSILON*Math.max(1,basis)*8) {
        mark.dataset.returnTone=difference>0?'journal-positive':'journal-negative';
      }
      const title = document.createElementNS(ns,'title');
      title.textContent=mark.getAttribute('aria-label'); mark.append(title);
      const label = make('text', {class:'journal-chart-label journal-extreme-label'});
      label.textContent=kind==='low'?'L':'H';
      mark.addEventListener('pointerenter',()=>select(bars.indexOf(bar)));
      mark.addEventListener('focus',()=>select(bars.indexOf(bar)));
      mark.addEventListener('keydown',event=>{
        if(event.key==='Escape'){hide();event.preventDefault();}
        if(event.key==='Enter'||event.key===' '){select(bars.indexOf(bar));event.preventDefault();}
      });
      return {kind,bar,mark,label};
    });
    const touches = Object.fromEntries(['stop','target'].map(kind => {
      const mark=make('circle',{r:5,class:`journal-scenario-touch journal-touch-${kind}`,
        'data-scenario-touch':kind, tabindex:0,role:'button'});
      const show=()=>{
        const touch=touches[kind];
        if(drag || !touch.bar)return;
        select(bars.indexOf(touch.bar));
        inspectionAnchor=mark;context.textContent=touch.detail;
        context.hidden=false;positionTooltip();
      };
      mark.addEventListener('pointerenter',show);mark.addEventListener('focus',show);
      mark.addEventListener('click',show);
      mark.addEventListener('keydown',event=>{
        if(event.key==='Escape'){event.preventDefault();hide();}
        if(event.key==='Enter'||event.key===' '){event.preventDefault();show();}
      });
      return [kind,{mark,bar:null,detail:"",show}];
    }));
    function positionTooltip() {
      if (selected<0 || tooltip.hidden) return;
      const box=root.getBoundingClientRect(), point=(inspectionAnchor||points[selected]).getBoundingClientRect();
      const x=point.left+point.width/2-box.left, y=point.top+point.height/2-box.top;
      tooltip.style.left=`${Math.max(0,Math.min(box.width-tooltip.offsetWidth,x-tooltip.offsetWidth/2))}px`;
      tooltip.style.top=`${y>=tooltip.offsetHeight+12?y-tooltip.offsetHeight-12:y+12}px`;
    }
    function hide() {
      tooltip.hidden=true;inspectionAnchor=null;context.hidden=true;
      points.forEach(point=>{point.classList.remove('is-selected');point.setAttribute('aria-pressed','false');});
    }
    function select(index) {
      if(drag || (selected===index && !tooltip.hidden && !inspectionAnchor))return;
      inspectionAnchor=null;context.hidden=true;
      selected=index;
      points.forEach((point,i)=>{
        point.classList.toggle('is-selected',i===index);
        point.setAttribute('aria-pressed',String(i===index));
        point.setAttribute('tabindex',i===index?'0':'-1');
      });
      const data=points[index].dataset;
      tooltip.querySelector('[data-price-date]').textContent=data.dateLabel;
      ['close','low','high','return'].forEach(key=>{
        tooltip.querySelector(`[data-price-${key}]`).textContent=data[key];
      });
      tooltip.querySelector('[data-price-return]').className=data.returnTone;
      tooltip.hidden=false; positionTooltip();
    }
    const price = kind => basis*(1+(kind==='stop'?-1:1)*levels[kind]/100);
    const valid = (kind,value) => Number.isFinite(value) && value>=.1 && value<=(kind==='stop'?99.9:10000);
    function render() {
      const {width,height}=svg.getBoundingClientRect(); if(!width||!height)return;
      const low=Math.min(baseLow,price('stop'));
      const high=Math.max(baseLow+baseSpread,price('target'));
      const padding=Math.max((high-low)*.12,.01);
      if(!drag)scale={low:Math.max(0,low-padding),high:high+padding};
      const span=scale.high-scale.low;
      const x=f=>12+Number(f)*(width-24);
      const y=v=>height-32-(v-scale.low)/span*(height-64);
      svg.setAttribute('viewBox',`0 0 ${width} ${height}`);
      bars.forEach(bar=>{
        bar.point.setAttribute('cx',x(bar.point.dataset.xFraction));
        bar.point.setAttribute('cy',y(bar.close));
      });
      svg.querySelectorAll('[data-price-segment]').forEach(line=>{
        const segment=bars.filter(bar=>bar.point.dataset.segment===line.dataset.priceSegment);
        line.setAttribute('points',segment.map(bar=>`${x(bar.point.dataset.xFraction)},${y(bar.close)}`).join(' '));
        const range=svg.querySelector(`[data-price-range="${line.dataset.priceSegment}"]`);
        const upper=segment.map(bar=>`${x(bar.point.dataset.xFraction)} ${y(bar.high)}`);
        const lower=[...segment].reverse().map(bar=>`${x(bar.point.dataset.xFraction)} ${y(bar.low)}`);
        range.setAttribute('d',`M ${[...upper,...lower].join(' L ')} Z`);
      });
      const entry=svg.querySelector('[data-entry-fraction]');
      const entryY=y(basis);
      entry.setAttribute('x2',width-12);entry.setAttribute('y1',entryY);entry.setAttribute('y2',entryY);
      breakeven.setAttribute('y2',height);
      breakeven.querySelectorAll('stop').forEach(stop=>stop.setAttribute('offset',entryY/height));
      const exit=svg.querySelector('[data-exit-fraction]');
      if(exit){exit.setAttribute('x1',x(exit.dataset.exitFraction));exit.setAttribute('x2',x(exit.dataset.exitFraction));exit.setAttribute('y2',height-25);}
      extrema.forEach(({kind,bar,mark,label})=>{
        const px=x(bar.point.dataset.xFraction),py=y(bar[kind]);
        mark.setAttribute('cx',px);mark.setAttribute('cy',py);
        label.setAttribute('x',Math.min(width-22,Math.max(12,px+8)));
        label.setAttribute('y',py+(kind==='low'?18:-10));
      });
      const epsilon=Number.EPSILON*Math.max(1,basis,price('target'))*8;
      touches.stop.bar=bars.find(bar=>bar.low<=price('stop')+epsilon)||null;
      touches.target.bar=bars.find(bar=>bar.high>=price('target')-epsilon)||null;
      const sameMinute=touches.stop.bar && touches.target.bar &&
        touches.stop.bar.timestamp===touches.target.bar.timestamp;
      // A minute's close need not reach its high/low or a touched threshold.
      // Connect those events to the observed range without inventing ordering.
      const eventBars=new Set([
        ...extrema.map(item=>item.bar), touches.stop.bar, touches.target.bar
      ].filter(Boolean));
      events.replaceChildren();
      eventBars.forEach(bar=>{
        const px=x(bar.point.dataset.xFraction), top=y(bar.high), bottom=y(bar.low);
        events.append(make('line', {
          x1:px,x2:px,y1:top,y2:bottom,'data-price-event-whisker':'',
          class:'journal-price-whisker'
        }));
        [top,bottom].forEach(py=>events.append(make('line', {
          x1:px-4,x2:px+4,y1:py,y2:py,class:'journal-price-whisker'
        })));
        events.append(make('circle', {
          cx:px,cy:y(bar.close),r:2.5,class:'journal-event-close'
        }));
      });
      ['stop','target'].forEach(kind=>{
        const {mark,bar}=touches[kind];
        mark.style.display=bar?'':'none';
        if(!bar)return;
        mark.setAttribute('cx',x(bar.point.dataset.xFraction));
        mark.setAttribute('cy',y(price(kind)));
        const detail=`First observed ${kind} touch at ${money(price(kind))} · ${bar.date}. `+
          (sameMinute?'Both levels observed in this minute; order unknown. ':'')+
          (root.hasAttribute('data-scenario-incomplete')?'History incomplete; an earlier touch may be missing. ':'')+
          'Independent hypothetical level, not a confirmed fill.';
        mark.setAttribute('aria-label',detail);touches[kind].detail=detail;
      });
      // Move nearby labels apart while the leader retains the exact level.
      const labelHeight=Math.max(labels.stop.offsetHeight,labels.target.offsetHeight,26);
      const gap=labelHeight+5;
      let targetY=Math.max(16,y(price('target')));
      let stopY=Math.max(y(price('stop')),targetY+gap);
      const covered=kind=>touches[kind].bar &&
        x(touches[kind].bar.point.dataset.xFraction)>=width-12-labels[kind].offsetWidth-8;
      if(covered('target'))targetY=Math.max(16,targetY-gap);
      if(covered('stop'))stopY=Math.min(height-18,stopY+gap);
      if(stopY>height-18){targetY-=stopY-(height-18);stopY=height-18;}
      const offset=svg.getBoundingClientRect().top-root.getBoundingClientRect().top;
      ['stop','target'].forEach(kind=>{
        const py=y(price(kind)),labelY=kind==='stop'?stopY:targetY;
        [lines[kind],hits[kind]].forEach(line=>{
          line.setAttribute('x1',12);line.setAttribute('x2',width-12);
          line.setAttribute('y1',py);line.setAttribute('y2',py);
        });
        leaders[kind].setAttribute('x1',width-12);leaders[kind].setAttribute('x2',width-12);
        leaders[kind].setAttribute('y1',py);leaders[kind].setAttribute('y2',labelY);
        labels[kind].style.top=`${offset+labelY-labels[kind].offsetHeight/2}px`;
        root.querySelector(`[data-scenario-price="${kind}"]`).textContent=money(price(kind));
        const grip=root.querySelector(`[data-scenario-grip="${kind}"]`);
        grip.setAttribute('aria-label',`Hypothetical ${kind} ${money(price(kind))}, ${levels[kind]} percent. Use Up and Down arrows to move the price.`);
      });
      positionTooltip();
    }
    function update(kind,value) {
      hide();
      levels[kind]=Math.round(value*10)/10;
      if(drag || document.activeElement!==fields[kind])fields[kind].value=String(levels[kind]);
      render();
    }
    Object.entries(fields).forEach(([kind,input])=>{
      input.addEventListener('focus',()=>{committed[kind]=levels[kind];hide();input.select();});
      input.addEventListener('input',()=>{
        const value=input.valueAsNumber,okay=valid(kind,value);
        input.setAttribute('aria-invalid',String(!okay));error.hidden=okay;
        error.textContent=okay?'':`Enter a ${kind} percentage from 0.1 to ${kind==='stop'?'99.9':'10000'}.`;
        if(okay)update(kind,value);
      });
      input.addEventListener('blur',()=>{
        if(valid(kind,input.valueAsNumber))committed[kind]=levels[kind];
        else update(kind,committed[kind]);
        input.value=String(levels[kind]);input.removeAttribute('aria-invalid');error.hidden=true;render();
      });
      input.addEventListener('keydown',event=>{
        if(event.key==='Enter'){event.preventDefault();if(valid(kind,input.valueAsNumber))input.blur();}
        if(event.key==='Escape'){event.preventDefault();update(kind,committed[kind]);input.value=String(committed[kind]);input.blur();}
      });
    });
    function finishDrag(event,cancel=false) {
      if(!drag || event.pointerId!==drag.id)return;
      const previous=drag;drag=null;
      if(cancel)update(previous.kind,previous.original);
      committed[previous.kind]=levels[previous.kind];
      if(previous.element.hasPointerCapture(event.pointerId))previous.element.releasePointerCapture(event.pointerId);
      root.classList.remove('is-dragging');render();
    }
    root.addEventListener('pointerdown',event=>{
      const handle=event.target.closest('[data-scenario-drag]');
      if(!handle || event.target.closest('input') || event.button!==0)return;
      event.preventDefault();
      Object.values(fields).forEach(input=>input.blur());
      hide();
      let kind=handle.dataset.scenarioDrag;
      if(handle.classList.contains('journal-scenario-hit')){
        const py=event.clientY-svg.getBoundingClientRect().top;
        kind=['stop','target'].reduce((best,key)=>
          Math.abs(Number(hits[key].getAttribute('y1'))-py)<Math.abs(Number(hits[best].getAttribute('y1'))-py)?key:best);
      }
      drag={kind,id:event.pointerId,original:levels[kind],startY:event.clientY,element:handle,scale:{...scale}};
      handle.setPointerCapture(event.pointerId);root.classList.add('is-dragging');
    });
    root.addEventListener('pointermove',event=>{
      if(!drag||event.pointerId!==drag.id)return;
      event.preventDefault();
      const height=svg.getBoundingClientRect().height;
      const originalPrice=basis*(1+(drag.kind==='stop'?-1:1)*drag.original/100);
      const movedPrice=originalPrice-(event.clientY-drag.startY)/(height-64)*(drag.scale.high-drag.scale.low);
      const percent=(drag.kind==='stop'?1-movedPrice/basis:movedPrice/basis-1)*100;
      update(drag.kind,Math.max(.1,Math.min(drag.kind==='stop'?99.9:10000,percent)));
    });
    root.addEventListener('pointerup',event=>finishDrag(event));
    root.addEventListener('pointercancel',event=>finishDrag(event,true));
    root.addEventListener('lostpointercapture',event=>finishDrag(event,true));
    document.addEventListener('keydown',event=>{
      if(event.key==='Escape'&&drag){const current=drag;finishDrag({pointerId:current.id},true);event.preventDefault();}
    }, {signal:listeners.signal});
    root.addEventListener('keydown',event=>{
      const grip=event.target.closest('[data-scenario-grip]');
      if(!grip||!['ArrowUp','ArrowDown'].includes(event.key))return;
      event.preventDefault();const kind=grip.dataset.scenarioGrip;
      const direction=(event.key==='ArrowUp'?1:-1)*(kind==='stop'?-1:1);
      update(kind,Math.max(.1,Math.min(kind==='stop'?99.9:10000,levels[kind]+direction*(event.shiftKey?1:.1))));
      committed[kind]=levels[kind];
    });
    points.forEach((point,index)=>{
      point.addEventListener('pointerenter',()=>select(index));point.addEventListener('focus',()=>select(index));point.addEventListener('click',()=>select(index));
      point.addEventListener('keydown',event=>{
        let next=index;
        if(event.key==='Escape'){event.preventDefault();hide();return;}
        if(event.key==='ArrowRight')next=Math.min(points.length-1,index+1);
        else if(event.key==='ArrowLeft')next=Math.max(0,index-1);
        else if(event.key==='Home')next=0;else if(event.key==='End')next=points.length-1;
        else if(!['Enter',' '].includes(event.key))return;
        event.preventDefault();points[next].focus();select(next);
      });
    });
    const inspectPointer=event=>{
      if(drag || event.target.closest('[data-scenario-drag]')){hide();return;}
      const touch=event.target.closest('[data-scenario-touch]');
      if(touch){touches[touch.dataset.scenarioTouch].show();return;}
      if(event.target.closest('.journal-price-extreme'))return;
      const box=svg.getBoundingClientRect();
      const px=event.clientX-box.left,py=event.clientY-box.top;
      if(px<0||px>box.width||py<0||py>box.height){hide();return;}
      const fraction=(px-12)/Math.max(1,box.width-24);
      const nearest=points.reduce((best,point,i)=>Math.abs(Number(point.dataset.xFraction)-fraction)<Math.abs(Number(points[best].dataset.xFraction)-fraction)?i:best,0);
      // Inspect only a 10px corridor around an observed close or its connected
      // line segment. Never project a hover corridor across missing minutes.
      let distance=Math.hypot(px-Number(points[nearest].getAttribute('cx')),
        py-Number(points[nearest].getAttribute('cy')));
      const right=points.findIndex(point=>Number(point.getAttribute('cx'))>=px);
      if(right>0){
        const a=points[right-1],b=points[right];
        if(a.dataset.segment===b.dataset.segment){
          const ax=Number(a.getAttribute('cx')),bx=Number(b.getAttribute('cx'));
          const ay=Number(a.getAttribute('cy')),by=Number(b.getAttribute('cy'));
          const t=Math.max(0,Math.min(1,((px-ax)*(bx-ax)+(py-ay)*(by-ay))/((bx-ax)**2+(by-ay)**2)));
          distance=Math.min(distance,Math.hypot(px-(ax+t*(bx-ax)),py-(ay+t*(by-ay))));
        }
      }
      if(distance<=10)select(nearest);else hide();
    };
    root.addEventListener('pointermove',inspectPointer,true);root.addEventListener('mousemove',inspectPointer,true);root.addEventListener('pointerenter',inspectPointer);
    root.addEventListener('pointerleave',()=>{if(!root.contains(document.activeElement))hide();});
    root.addEventListener('focusout',event=>{if(!root.contains(event.relatedTarget))hide();});
    document.addEventListener('pointerdown',event=>{if(!root.contains(event.target))hide();},
      {signal:listeners.signal});
    const observer=new ResizeObserver(render);observer.observe(svg);render();
    const dispose=()=>{observer.disconnect();listeners.abort();};
    root.addEventListener('journal-price-dispose',dispose,{once:true});
    window.addEventListener('pagehide',dispose,{once:true,signal:listeners.signal});
  }

  document.querySelectorAll('[data-interactive-price]').forEach(initialize);
  document.querySelectorAll('[data-live-price-url]').forEach(panel => {
    if (panel.dataset.polling) return;
    panel.dataset.polling = 'true';
    const requests = new AbortController();
    let pending = false;
    const editing = () => panel.querySelector('.is-dragging, [data-scenario-input]:focus');
    async function refresh() {
      if (pending || editing() || document.hidden || !panel.isConnected) return;
      pending = true;
      try {
        const url = new URL(panel.dataset.livePriceUrl, window.location.href);
        url.searchParams.set('version', panel.dataset.livePriceVersion);
        const response = await fetch(url, {signal:requests.signal, cache:'no-store'});
        if (response.status === 204 || !response.ok) return;
        const update = await response.json();
        if (requests.signal.aborted || editing() || !panel.isConnected) return;
        const oldChart = panel.querySelector('[data-interactive-price]');
        const active = document.activeElement;
        const focusFields = ['data-timestamp', 'data-scenario-grip', 'data-scenario-touch', 'aria-label'];
        const focusField = panel.contains(active) && focusFields.find(name => active.hasAttribute(name));
        const focusValue = focusField && active.getAttribute(focusField);
        const levels = Object.fromEntries([...panel.querySelectorAll('[data-scenario-input]')]
          .map(input => [input.dataset.scenarioInput, input.value]));
        oldChart?.dispatchEvent(new Event('journal-price-dispose'));
        panel.innerHTML = update.chart;
        panel.dataset.livePriceVersion = update.version;
        panel.querySelectorAll('[data-scenario-input]').forEach(input => {
          const level = levels[input.dataset.scenarioInput];
          if (level !== undefined) input.value = level;
        });
        panel.querySelectorAll('[data-interactive-price]').forEach(initialize);
        if (focusField) {
          const candidates = [...panel.querySelectorAll(`[${focusField}][tabindex]`),
            ...panel.querySelectorAll('button[data-scenario-grip]')];
          const restored = candidates.find(item => item.getAttribute(focusField) === focusValue);
          (restored || panel.querySelector('[data-price-point]'))?.focus({preventScroll:true});
        }
        const summary = panel.closest('.journal-position-layout')?.querySelector('.journal-analysis-sidebar');
        if (summary && !summary.contains(document.activeElement)) {
          const fragment = document.createElement('template');
          fragment.innerHTML = update.summary;
          summary.replaceChildren(...fragment.content.firstElementChild.childNodes);
        }
      } catch (_) {
        // A later poll can pick up bars after a temporary local connection failure.
      } finally {
        pending = false;
      }
    }
    const timer = window.setInterval(refresh, 10000);
    window.addEventListener('pagehide', () => {
      window.clearInterval(timer);
      requests.abort();
    }, {once:true});
  });
})();
