import React, { useEffect, useRef, useState, useMemo } from 'react';
import { Link, useLocation, useNavigate } from 'react-router-dom';
import CuraiIcon from '../../components/common/CuraiIcon';
import { canOpenPath, homeForUser } from '../../utils/permissions';
import { useGuide } from '../../context/GuideContext';
import { filterTopics, getHelpPath, resolveHelpLocation, resolveReturnPath } from './helpNavigation';
import { getHelpLocale, helpLanguages, readHelpLanguage, saveHelpLanguage, imageCount, sectionCount, catalogCount } from './helpLocale';
import './HelpCenter.css';

function ScreenshotViewer({ image, onClose, labels }) {
  const dialog = useRef(null);
  useEffect(() => {
    const el = dialog.current;
    if (!el) return undefined;
    const before = document.activeElement;
    el.showModal();
    return () => {
      if (el.open) el.close();
      before?.focus?.();
    };
  }, []);
  return (
    <dialog ref={dialog} className="help-viewer" aria-label={image.caption} onCancel={onClose}
      onClick={event => { if (event.target === dialog.current) onClose(); }}>
      <div className="help-viewer-header">
        <strong>{image.caption}</strong>
        <button type="button" className="help-icon-button" onClick={onClose} aria-label={labels.closeShot} autoFocus>
          <CuraiIcon name="close" />
        </button>
      </div>
      <img src={image.src} alt={image.caption} width={image.width} height={image.height} />
    </dialog>
  );
}

function TopicCard({ topic, returnState, locale }) {
  return (
    <Link className="help-topic-card" to={getHelpPath(topic.c, topic.id)} state={returnState}>
      <span className="help-topic-icon"><CuraiIcon name={topic.icon} /></span>
      <span className="help-topic-copy">
        <strong>{topic.title}</strong>
        <span>{topic.desc}</span>
        <small>{imageCount(topic.images.length,locale.lang)}</small>
      </span>
      <CuraiIcon name="arrow-right" className="help-topic-arrow" />
    </Link>
  );
}

function CategoryCard({ category, returnState, locale }) {
  const topicCount = locale.topics.filter(t => t.c === category.id).length;
  return (
    <Link to={getHelpPath(category.id)} state={returnState} className="help-category-card">
      <span className="help-category-icon"><CuraiIcon name={category.icon} /></span>
      <span className="help-category-kicker">{category.name}</span>
      <h2>{category.title}</h2>
      <p>{category.description}</p>
      <div className="help-card-bottom"><span>{sectionCount(topicCount,locale.lang)}</span><span className="help-card-link">{locale.labels.open} <CuraiIcon name="arrow-right" /></span></div>
    </Link>
  );
}

function SearchField({ value, onChange, id, labels }) {
  return (
    <label className="help-search" htmlFor={id}>
      <CuraiIcon name="search" />
      <input id={id} type="search" value={value} onChange={e => onChange(e.target.value)}
        placeholder={id === "help-home-search" ? labels.searchHome : labels.search} aria-label={labels.search} />
      {value && <button type="button" onClick={() => onChange('')} className="help-icon-button" aria-label={labels.clear}><CuraiIcon name="close" /></button>}
    </label>
  );
}

export default function HelpCenter({ user }) {
  const location = useLocation();
  const navigate = useNavigate();
  const { openGuideModal } = useGuide();
  const [language,setLanguage] = useState(() => readHelpLanguage());
  const locale = getHelpLocale(language);
  const { labels, categories, topics:helpTopics, alternateTopics } = locale;
  const { category, topic, invalid } = resolveHelpLocation(location.pathname, helpTopics, categories);
  const returnTo = resolveReturnPath(location.state?.returnTo, user, canOpenPath, homeForUser);
  const returnState = useMemo(() => ({ returnTo }), [returnTo]);
  const [query, setQuery] = useState('');
  const [image, setImage] = useState(null);
  const categoryTopics = category ? helpTopics.filter(t => t.c === category.id) : [];
  const results = filterTopics(helpTopics, query, alternateTopics);
  const relevant = query.trim() ? results : categoryTopics;
  useEffect(() => {
    setQuery('');
    setImage(null);
    window.scrollTo(0, 0);
  }, [location.pathname]);
  const back = () => navigate(returnTo, { replace: true });
  const startGuide = () => { openGuideModal(); navigate(returnTo, { replace: true }); };
  const index = topic ? categoryTopics.findIndex(t => t.id === topic.id) : -1;
  const prev = index > 0 ? categoryTopics[index-1] : null;
  const next = index >= 0 && index < categoryTopics.length-1 ? categoryTopics[index+1] : null;

  return (
    <div className="help-center curai-surface-root" lang={locale.lang}>
      <header className="help-topbar">
        <Link to="/help" state={returnState} className="help-brand" aria-label={labels.brand}>
          <span className="help-wordmark">curai</span>
          <span className="help-top-divider" />
          <span className="help-top-title"><CuraiIcon name="help" /> {labels.help}</span>
        </Link>
        <div className="help-top-actions">
          <select className="help-language" value={language} aria-label={labels.language} title={labels.language} onChange={event => setLanguage(saveHelpLanguage(event.target.value))}>{helpLanguages.map(option=><option key={option.id} value={option.id} lang={option.id}>{option.label}</option>)}</select>
          <button type="button" className="help-ghost" onClick={startGuide} title={labels.guideTitle} aria-label={labels.guide}><CuraiIcon name="play" /> <span>{labels.guide}</span></button>
          <button type="button" className="help-back" onClick={back} aria-label={labels.back} title={labels.back}><CuraiIcon name="arrow-left" /><span>{labels.back}</span></button>
        </div>
      </header>

      <main className="help-main" id="help-main">
        {!category && !invalid ? <>
          <section className="help-hero">
            <div className="help-hero-mark"><CuraiIcon name="directory" /></div>
            <div className="help-hero-inner">
              <span className="help-eyebrow">{labels.center}</span>
              <h1>{labels.welcome}</h1>
              <p>{labels.intro}</p>
              <SearchField id="help-home-search" value={query} onChange={setQuery} labels={labels} />
              <div className="help-hero-meta"><span><CuraiIcon name="check" /> {labels.stepsMeta}</span><span><CuraiIcon name="file" /> {labels.shotsMeta}</span></div>
            </div>
          </section>
          {query.trim() ? <section className="help-section" aria-live="polite">
            <div className="help-section-title"><div><h2>{labels.results}</h2><p>{labels.found} {results.length}</p></div></div>
            {results.length ? <div className="help-topic-grid">{results.map(t => <TopicCard key={t.id} topic={t} returnState={returnState} locale={locale}/>)}</div> : <div className="help-empty"><CuraiIcon name="search"/><h3>{labels.noResults}</h3><p>{labels.retryCategory}</p></div>}
          </section> : <>
            <section className="help-section">
              <div className="help-section-title"><div><h2>{labels.chooseSpace}</h2><p>{labels.startCategory}</p></div><span className="help-section-count">{catalogCount(categories.length,helpTopics.length,locale.lang)}</span></div>
              <div className="help-category-grid">{categories.map(c => <CategoryCard key={c.id} category={c} returnState={returnState} locale={locale}/>)}</div>
            </section>
            <section className="help-section">
              <div className="help-section-title"><div><h2>{labels.start}</h2><p>{labels.common}</p></div></div>
              <div className="help-topic-grid">{['calendar','patients','consultations','leads'].map(id => helpTopics.find(t => t.id === id)).filter(Boolean).map(t => <TopicCard key={t.id} topic={t} returnState={returnState} locale={locale}/>)}</div>
            </section>
          </>}
        </> : invalid ? <div className="help-empty">
          <CuraiIcon name="help" /><h1>{labels.missing}</h1><p>{labels.missingDetail}</p><Link to="/help" state={returnState} className="help-primary">{labels.home}</Link>
        </div> :
          <div className="help-layout">
            <aside className="help-sidebar" aria-label={labels.sections}>
              <Link to="/help" state={returnState} className="help-side-back"><CuraiIcon name="arrow-left" /> {labels.allCategories}</Link>
              <SearchField id="help-section-search" value={query} onChange={setQuery} labels={labels} />
              {categories.map(c => (
                <div key={c.id} className="help-side-section">
                  <Link to={getHelpPath(c.id)} state={returnState} className={c.id===category.id ? 'help-side-category active' : 'help-side-category'}><CuraiIcon name={c.icon} />{c.name}<CuraiIcon name="arrow-right" /></Link>
                  {c.id === category.id && !query.trim() && <nav aria-label={c.name}>{helpTopics.filter(t => t.c===c.id).map(t => <Link key={t.id} className={'help-side-item'+(t.id===topic?.id?' active':'')} aria-current={t.id===topic?.id?'page':undefined} to={getHelpPath(c.id,t.id)} state={returnState}>{t.title}</Link>)}</nav>}
                </div>
              ))}
            </aside>
            <section className="help-content">
              <nav className="help-breadcrumb" aria-label={labels.navigation}><Link to="/help" state={returnState}>{labels.help}</Link><span> / </span><Link to={getHelpPath(category.id)} state={returnState}>{category.name}</Link>{topic && <><span> / </span><span>{topic.title}</span></>}</nav>
              {query.trim() ? <>
                <h1>{labels.results}</h1><p className="help-subtitle">{labels.found} {results.length}</p>
                {results.length ? <div className="help-topic-grid">{results.map(t => <TopicCard key={t.id} topic={t} returnState={returnState} locale={locale}/>)}</div> : <div className="help-empty"><CuraiIcon name="search" /><p>{labels.retry}</p></div>}
              </> : topic ? <article className="help-article">
                <div className="help-article-heading">
                  <span className="help-topic-icon"><CuraiIcon name={topic.icon} /></span>
                  <div><span className="help-eyebrow">{category.name} · {labels.instruction}</span><h1>{topic.title}</h1></div>
                </div>
                <p className="help-article-intro">{topic.desc}</p>
                <div className="help-step-card">
                  <h2>{labels.how}</h2>
                  <ol>{topic.steps.map((step,i) => <li key={step}><span className="help-step-number">{i+1}</span><div>{step}</div></li>)}</ol>
                  {topic.note && <div className="help-tip"><CuraiIcon name="help" /><p>{topic.note}</p></div>}
                  {topic.route && canOpenPath(user,topic.route) && <button type="button" className="help-open-section" onClick={() => navigate(topic.route)}><CuraiIcon name="arrow-right" /> {labels.openSection}</button>}
                </div>
                <div className="help-section-title help-gallery-heading"><div><h2>{labels.interface}</h2><p>{labels.gallery}</p></div><span className="help-section-count">{imageCount(topic.images.length,locale.lang)}</span></div>
                <div className="help-gallery">
                  {topic.images.map((img,i) => <figure key={img.src} className={i===0?'help-screenshot featured':'help-screenshot'}>
                    <button type="button" onClick={() => setImage(img)} aria-label={labels.zoom+' '+img.caption}>
                      <img src={img.src} alt={img.caption} width={img.width} height={img.height} loading="lazy" decoding="async" />
                      <span className="help-zoom"><CuraiIcon name="fullscreen" /></span>
                    </button>
                    <figcaption><span className="help-shot-no">{String(i+1).padStart(2,'0')}</span>{img.caption}</figcaption>
                  </figure>)}
                </div>
                <nav className="help-pagination" aria-label={labels.other}>
                  {prev ? <Link to={getHelpPath(prev.c,prev.id)} state={returnState}><CuraiIcon name="arrow-left" /><span><small>{labels.prev}</small>{prev.title}</span></Link> : <span/>}
                  {next ? <Link to={getHelpPath(next.c,next.id)} state={returnState}><span><small>{labels.next}</small>{next.title}</span><CuraiIcon name="arrow-right" /></Link> : <span/>}
                </nav>
              </article> : <>
                <div className="help-category-heading"><span className="help-category-icon"><CuraiIcon name={category.icon}/></span><div><span className="help-eyebrow">{category.name} · {labels.help}</span><h1>{category.title}</h1><p className="help-subtitle">{category.description}</p></div></div>
                <div className="help-topic-grid">{relevant.map(t => <TopicCard key={t.id} topic={t} returnState={returnState} locale={locale}/>)}</div>
              </>}
            </section>
          </div>}
      </main>
      <footer className="help-footer"><span>{labels.footer}</span><span>{labels.footerData}</span></footer>
      {image && <ScreenshotViewer image={image} labels={labels} onClose={() => setImage(null)} />}
    </div>
  );
}
